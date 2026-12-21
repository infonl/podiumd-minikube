"""podiumd_minikube.provision: starting the node, tuning it and loading the chart's images."""

import json
import tempfile

from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import FakeRun
from conftest import patch_all
from conftest import recorder

from podiumd_minikube import chart
from podiumd_minikube import cni
from podiumd_minikube import dependency
from podiumd_minikube import disk
from podiumd_minikube import edge_access
from podiumd_minikube import gateway
from podiumd_minikube import memory
from podiumd_minikube import pki
from podiumd_minikube import provision
from podiumd_minikube import releases
from podiumd_minikube import waf
from podiumd_minikube.paths import PROFILE
from podiumd_minikube.process import UserError

SSH = ("minikube", "ssh", "-p", PROFILE, "--")


@pytest.fixture(autouse=True)
def private_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def _static_pod(name: str) -> str:
    return f"apiVersion: v1\nkind: Pod\nmetadata:\n  name: {name}\nspec:\n  containers:\n  - name: {name}\n"


@pytest.mark.parametrize(("status", "started"), [(0, False), (1, True)])
def test_start_minikube_starts_only_a_stopped_profile(
    fake_run: FakeRun, monkeypatch: pytest.MonkeyPatch, *, status: int, started: bool
):
    checked: list[str] = []
    monkeypatch.setattr(cni, "write_manifest", lambda: "/c/cilium.yaml")
    monkeypatch.setattr(memory, "check", recorder(checked, "memory"))
    fake_run.on("minikube", "status", returncode=status)
    provision.start_minikube(4, 8192)
    starts = fake_run.ran("minikube", "start")
    assert bool(starts) == started
    assert checked == ([] if started else ["memory"])
    if started:
        assert starts[0][:7] == ["minikube", "start", "-p", PROFILE, "--driver=docker", "--cpus=4", "--memory=8192"]
        assert "--cni=/c/cilium.yaml" in starts[0]
        assert f"--extra-config=kubelet.max-pods={provision.MAX_PODS}" in starts[0]


@pytest.mark.parametrize(
    ("control_plane", "services", "kubelet_config", "restarted"),
    [
        (["etcd"], ["containerd"], False, ["containerd", "kubelet"]),
        ([], [], True, ["kubelet"]),
        ([], ["kubelet"], True, ["kubelet"]),
        ([], [], False, []),
    ],
)
def test_start_node_writes_the_tuning_then_restarts_the_kubelet_once(
    fake_run: FakeRun,
    monkeypatch: pytest.MonkeyPatch,
    *,
    control_plane: list[str],
    services: list[str],
    kubelet_config: bool,
    restarted: list[str],
):
    calls: list[str] = []
    monkeypatch.setenv("MINIKUBE_CPUS", "4")
    patch_all(
        monkeypatch,
        {
            (memory, "host_cpus"): lambda: 16,
            (memory, "wanted"): lambda: 8192,
            (provision, "start_minikube"): lambda cpus, mb: calls.append(f"start {cpus} {mb}"),
            (cni, "apply"): recorder(calls, "apply"),
            (provision, "tune_control_plane"): lambda: list(control_plane),
            (provision, "tune_node_services"): lambda: list(services),
            (provision, "tune_kubelet"): lambda: kubelet_config,
            (provision, "restart_node_services"): lambda names: calls.append(f"restart {names}"),
            (provision, "wait_for_control_plane"): lambda names: calls.append(f"wait {names}"),
        },
    )
    provision.start_node(recorder(calls, "while_starting"))
    assert calls[:2] == ["start 4 8192", f"restart {restarted}"]
    # while_starting runs beside the waits for the control plane and then Cilium.
    assert [call for call in calls[2:] if call != "while_starting"] == [f"wait {control_plane}", "apply"]
    assert "while_starting" in calls[2:]
    assert fake_run.ran("docker", "update") == [["docker", "update", "--cpus=4", "--cpuset-cpus=0-3", PROFILE]]


def _apiserver(env: dict[str, str], ready: list[bool]) -> str:
    return json.dumps(
        {
            "spec": {"containers": [{"env": [{"name": name, "value": value} for name, value in env.items()]}]},
            "status": {"containerStatuses": [{"ready": state} for state in ready]},
        }
    )


TUNED = provision.CONTROL_PLANE_ENV["kube-apiserver"]


@pytest.mark.parametrize(
    ("returncode", "pod", "ready"),
    [
        (1, "", False),
        (0, _apiserver(TUNED, [True]), True),
        (0, _apiserver(TUNED, [False]), False),
        (0, _apiserver(TUNED, []), False),
        (0, _apiserver({"GOGC": "50"}, [True]), False),
    ],
)
def test_tune_control_plane_writes_untuned_pods_and_waits_until_tuned_and_ready(
    fake_run: FakeRun, monkeypatch: pytest.MonkeyPatch, *, returncode: int, pod: str, ready: bool
):
    tuned = {name: provision.with_control_plane_env(_static_pod(name)) or "" for name in provision.CONTROL_PLANE_ENV}
    tuned["kube-apiserver"] = _static_pod("kube-apiserver")
    for name, manifest in tuned.items():
        fake_run.on(*SSH, f"sudo cat {provision.STATIC_PODS}/{name}.yaml", stdout=manifest)
    fake_run.on(
        "kubectl", "get", "pod", "-n", "kube-system", f"kube-apiserver-{PROFILE}", returncode=returncode, stdout=pod
    )
    monkeypatch.setattr(provision, "CONTROL_PLANE_TIMEOUT", 0)
    changed = provision.tune_control_plane()
    assert changed == ["kube-apiserver"]
    if ready:
        provision.wait_for_control_plane(changed)
    else:
        with pytest.raises(UserError, match="kube-apiserver not ready 0s after its env change"):
            provision.wait_for_control_plane(changed)
    assert [call[-1] for call in fake_run.ran("minikube", "cp")] == ["/etc/kubernetes/.kube-apiserver.yaml"]
    moved = [call[-1] for call in fake_run.ran(*SSH) if "sudo mv" in call[-1]]
    assert len(moved) == 1
    assert "sudo chmod 600 /etc/kubernetes/.kube-apiserver.yaml" in moved[0]
    assert moved[0].endswith(
        "sudo mv /etc/kubernetes/.kube-apiserver.yaml /etc/kubernetes/manifests/kube-apiserver.yaml"
    )


def test_tune_node_services_writes_only_what_differs(fake_run: FakeRun):
    (path, content) = provision.node_drop_ins()["kubelet"]
    fake_run.on(*SSH, f"cat {path} 2>/dev/null || true", stdout=content)
    assert provision.tune_node_services() == ["containerd", "systemd-journald"]
    assert len(fake_run.ran("minikube", "cp")) == 2
    assert not [call for call in fake_run.ran(*SSH) if "systemctl" in call[-1]]


def test_restart_node_services_restarts_them_in_one_command(fake_run: FakeRun):
    provision.restart_node_services([])
    provision.restart_node_services(["containerd", "kubelet"])
    assert fake_run.calls == [[*SSH, "sudo systemctl daemon-reload && sudo systemctl restart containerd kubelet"]]


RESOLV = "nameserver 192.168.49.1\nsearch home\n"
KUBELET = "kind: KubeletConfiguration\n"


@pytest.mark.parametrize(
    ("pod_resolv", "kubelet", "written"),
    [
        ("nameserver 192.168.49.1\n", provision.tuned_kubelet_config(KUBELET) or "", []),
        ("", KUBELET, [provision.POD_RESOLV_CONF, provision.KUBELET_CONFIG]),
    ],
)
def test_tune_kubelet_writes_only_what_differs(fake_run: FakeRun, pod_resolv: str, kubelet: str, written: list[str]):
    fake_run.on(*SSH, "cat /etc/resolv.conf", stdout=RESOLV)
    fake_run.on(*SSH, f"cat {provision.POD_RESOLV_CONF} 2>/dev/null || true", stdout=pod_resolv)
    fake_run.on(*SSH, f"sudo cat {provision.KUBELET_CONFIG}", stdout=kubelet)
    changed = provision.tune_kubelet()
    commands = [call[-1] for call in fake_run.ran(*SSH)]
    assert [command.rsplit(" ", 1)[-1] for command in commands if "sudo mv" in command] == written
    assert changed == bool(written)
    assert not [command for command in commands if "systemctl" in command]


def test_chart_images_render_everything_without_digests(monkeypatch: pytest.MonkeyPatch):
    rendered = f"image: a/app:1.0@sha256:{'0' * 64}\nimage: b/db:2\n"
    monkeypatch.setattr(chart, "everything_args", lambda: ["--set", "x=1"])
    monkeypatch.setattr(releases, "umbrella_template", lambda *args: rendered if args == ("--set", "x=1") else "")
    assert provision.chart_images() == ["a/app:1.0", "b/db:2"]


def test_load_images_skips_what_minikube_has(fake_run: FakeRun, capsys: pytest.CaptureFixture[str]):
    fake_run.on("minikube", "image", "ls", stdout="docker.io/a/app:1.0\n")
    provision.load_images(["a/app:1.0"])
    assert not fake_run.ran("docker")
    assert "nothing to pull" in capsys.readouterr().out


def test_load_images_pulls_saves_and_loads_and_warns_on_failures(fake_run: FakeRun, capsys: pytest.CaptureFixture[str]):
    fake_run.on("minikube", "image", "ls", stdout="docker.io/a/app:1.0\n")
    fake_run.on("docker", "pull", "--platform", provision.PLATFORM, "c/bad:3", returncode=1)
    fake_run.on("docker", "save", "--platform", provision.PLATFORM, "c/bad:3", returncode=1, stderr="no such image")
    provision.load_images(["a/app:1.0", "b/db:2", "c/bad:3"])
    assert [call[-1] for call in fake_run.ran("docker", "pull")] == ["b/db:2", "c/bad:3"]
    assert sorted(call[4] for call in fake_run.ran("docker", "save")) == ["b/db:2", "c/bad:3"]
    (load,) = fake_run.ran("sh", "-c")
    assert load[3].endswith("/b_db_2.tar")
    assert load[4:] == provision.NODE_IMPORT
    err = capsys.readouterr().err
    assert "pulling c/bad:3 failed" in err
    assert "saving c/bad:3 failed" in err
    assert "no such image" in err
    assert "not in minikube after loading: b/db:2 c/bad:3" in err


def test_load_images_pulls_only_what_the_host_lacks_for_the_platform(fake_run: FakeRun):
    fake_run.on("docker", "image", "inspect", "a/app:1.0", stdout=f"{provision.PLATFORM}\n")
    fake_run.on("docker", "image", "inspect", "b/db:2", stdout="linux/arm64\n")
    fake_run.on("docker", "image", "inspect", "c/new:3", returncode=1)
    provision.load_images(["a/app:1.0", "b/db:2", "c/new:3"])
    assert [call[-1] for call in fake_run.ran("docker", "pull")] == ["b/db:2", "c/new:3"]
    assert sorted(call[4] for call in fake_run.ran("docker", "save")) == ["a/app:1.0", "b/db:2", "c/new:3"]


A_DIGEST = f"sha256:{'a' * 64}"
B_DIGEST = f"sha256:{'b' * 64}"


def _node_and_host(fake_run: FakeRun, node: list[dict[str, list[str]]], host: str) -> None:
    fake_run.on(
        "minikube",
        "ssh",
        "-p",
        PROFILE,
        "--",
        "sudo crictl images --digests -o json",
        stdout=json.dumps({"images": node}),
    )
    fake_run.on("docker", "images", "--digests", stdout=host)


def test_stale_images_compare_the_nodes_digest_else_the_hosts_for_a_loaded_image(fake_run: FakeRun):
    node = [
        {"repoTags": ["docker.io/a/pulled:1"], "repoDigests": [f"docker.io/a/pulled@{A_DIGEST}"]},
        {"repoTags": ["docker.io/library/loaded:2"], "repoDigests": []},
        {"repoTags": ["docker.io/c/rebuilt:3"], "repoDigests": [f"docker.io/c/rebuilt@{A_DIGEST}"]},
    ]
    _node_and_host(fake_run, node, f"loaded:2 loaded@{A_DIGEST}\n")
    pinned = [f"a/pulled:1@{A_DIGEST}", f"loaded:2@{B_DIGEST}", f"c/rebuilt:3@{B_DIGEST}", f"d/absent:4@{B_DIGEST}"]
    assert provision.stale_images(pinned) == [f"loaded:2@{B_DIGEST}", f"c/rebuilt:3@{B_DIGEST}"]


def test_stale_images_none_without_pinned_images(fake_run: FakeRun):
    assert provision.stale_images([]) == []
    assert not fake_run.calls


def test_refresh_images_pulls_by_digest_and_loads_under_the_tag(fake_run: FakeRun):
    provision.refresh_images([f"c/rebuilt:3@{B_DIGEST}"])
    assert fake_run.ran("docker", "pull")[0][-1] == f"c/rebuilt@{B_DIGEST}"
    assert fake_run.ran("docker", "tag") == [["docker", "tag", f"c/rebuilt@{B_DIGEST}", "c/rebuilt:3"]]
    assert fake_run.ran("docker", "save")[0][4] == "c/rebuilt:3"


EDGE_IMAGES = " ".join(
    sorted(["a/app:1.0", "cert-manager:2", "ngf:1", waf.IMAGE, gateway.geoip2_image(), edge_access.DOWNLOADER])
)


def test_provision_runs_every_step_in_order(fake_run: FakeRun, monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []
    patch_all(
        monkeypatch,
        {
            (disk, "check"): lambda need: calls.append(f"disk {need.fail_gib}"),
            (provision, "chart_images"): lambda: ["a/app:1.0"],
            (gateway, "ngf_template"): lambda: f"image: ngf:1@{B_DIGEST}",
            (gateway, "build_geoip2_image"): lambda: calls.append("build geoip2"),
            (pki, "cert_manager_template"): lambda: "image: cert-manager:2",
            (provision, "load_images"): lambda images: calls.append(f"load {' '.join(images)}"),
            (provision, "remove_old_images"): lambda images: calls.append(f"remove old {' '.join(images)}"),
        },
    )

    def start_node(while_starting: Callable[[], None]) -> None:
        calls.append("start_node")
        while_starting()

    steps = ((gateway, "install_crds"), (gateway, "install"), (pki, "install_cert_manager"), (pki, "install_issuer"))
    patch_all(
        monkeypatch,
        {
            (provision, "start_node"): start_node,
            (dependency, "sync"): recorder(calls, "sync"),
            **{(module, name): recorder(calls, name) for module, name in steps},
        },
    )
    provision.provision()
    # NGF and cert-manager install in parallel, in either order.
    assert [*calls[:-3], *sorted(calls[-3:-1]), calls[-1]] == [
        f"disk {disk.PROVISION.fail_gib}",
        "sync",
        "build geoip2",
        "start_node",
        f"load {EDGE_IMAGES}",
        f"remove old {EDGE_IMAGES}",
        "install_crds",
        "install",
        "install_cert_manager",
        "install_issuer",
    ]
    assert fake_run.calls == [
        ["kubectl", "label", "node", PROFILE, "kubernetes.azure.com/agentpool=userpool", "--overwrite"]
    ]


def test_old_tags_are_other_tags_of_the_charts_repositories():
    images = ["docker.io/library/busybox:1.37", "quay.io/keycloak/keycloak:26.8.1", "registry:5000/app:2"]
    local = [
        "busybox:1.36", "busybox:1.37", "quay.io/keycloak/keycloak:26.7.3", "quay.io/keycloak/keycloak:26.8.1",
        "registry:5000/app:1", "postgres:15", "busybox:<none>",
    ]  # fmt: skip
    assert provision.old_tags(images, local) == [
        "busybox:1.36",
        "quay.io/keycloak/keycloak:26.7.3",
        "registry:5000/app:1",
    ]


def test_remove_old_tags_runs_one_docker_rmi(fake_run: FakeRun):
    fake_run.on("docker", "images", stdout="busybox:1.36\nbusybox:1.37\npostgres:15\n")
    provision.remove_old_tags(["busybox:1.37"])
    assert fake_run.ran("docker", "rmi") == [["docker", "rmi", "busybox:1.36"]]


def test_old_node_images_are_unused_other_tags_of_the_charts_repositories():
    listed = [
        {"id": "sha256:wanted", "repoTags": ["docker.io/library/busybox:1.37", "docker.io/library/busybox:1.35"]},
        {"id": "sha256:old", "repoTags": ["docker.io/library/busybox:1.36", "docker.io/library/busybox:1.34"]},
        {"id": "sha256:digest", "repoTags": [], "repoDigests": ["docker.io/maykinmedia/open-inwoner@sha256:a1"]},
        {"id": "sha256:running", "repoTags": ["docker.io/maykinmedia/open-inwoner:2.4.6"]},
        {"id": "sha256:other", "repoTags": ["docker.io/library/postgres:15"]},
    ]
    images = ["busybox:1.37", "maykinmedia/open-inwoner:2.4.9"]
    assert provision.old_node_images(images, listed, {"sha256:running"}) == [
        "docker.io/library/busybox:1.36",
        "docker.io/maykinmedia/open-inwoner@sha256:a1",
    ]


CRICTL = ("minikube", "ssh", "-p", PROFILE, "--")


def test_remove_old_node_images_runs_one_crictl_rmi(fake_run: FakeRun):
    fake_run.on(*CRICTL, "sudo crictl images -o json", stdout='{"images": [{"id": "a", "repoTags": ["busybox:1.36"]}]}')
    fake_run.on(*CRICTL, "sudo crictl ps -a -o json", stdout='{"containers": []}')
    provision.remove_old_node_images(["busybox:1.37"])
    assert fake_run.ran(*CRICTL, "sudo crictl rmi busybox:1.36") == [[*CRICTL, "sudo crictl rmi busybox:1.36"]]


def test_remove_old_node_images_only_warns_when_the_node_fails(fake_run: FakeRun, capsys: pytest.CaptureFixture[str]):
    fake_run.on(*CRICTL, returncode=1)
    provision.remove_old_node_images(["busybox:1.37"])
    assert "older images stay on the node" in capsys.readouterr().err


def test_remove_old_images_cleans_the_host_and_the_node(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []
    monkeypatch.setattr(provision, "remove_old_tags", recorder(calls, "host"))
    monkeypatch.setattr(provision, "remove_old_node_images", recorder(calls, "node"))
    provision.remove_old_images(["busybox:1.37"])
    assert calls == ["host", "node"]
