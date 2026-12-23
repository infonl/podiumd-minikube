"""podiumd_minikube.deploy: helm options, the release order and the wait for a settled cluster."""

import argparse
import json

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import FakeRun
from conftest import patch_all
from conftest import recorder

from podiumd_minikube import chart
from podiumd_minikube import crds
from podiumd_minikube import dependency
from podiumd_minikube import deploy
from podiumd_minikube import deployed
from podiumd_minikube import disk
from podiumd_minikube import dns
from podiumd_minikube import gateway
from podiumd_minikube import hosts
from podiumd_minikube import keycloak
from podiumd_minikube import kiss
from podiumd_minikube import kube
from podiumd_minikube import manifests
from podiumd_minikube import memory
from podiumd_minikube import objecten
from podiumd_minikube import openbao
from podiumd_minikube import pki
from podiumd_minikube import postgres
from podiumd_minikube import process
from podiumd_minikube import provision
from podiumd_minikube import releases
from podiumd_minikube import replicas
from podiumd_minikube import tunnel
from podiumd_minikube import waf
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import serialize_yaml_all
from podiumd_minikube.paths import CHART_DIR
from podiumd_minikube.paths import NAMESPACE
from podiumd_minikube.paths import OLD_NAMESPACE
from podiumd_minikube.paths import RELEASE_NAME

SEAL = ["--set-file", "seal=key"]


@pytest.fixture
def fixed_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chart, "bundled_image_sets", list)
    monkeypatch.setattr(openbao, "seal_key_args", lambda: SEAL)


@pytest.mark.usefixtures("fixed_sets")
def test_options_full_adds_profiles_shape_and_extra_args(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(chart, "objecten_shape", lambda: chart.ObjectenShape(merged=True, sets=[]))
    monkeypatch.setattr(chart, "full_profile_sets", lambda: ["--set", "full=1"])
    selected = deploy.options(full=True, extra=["--set", "x=y"])
    assert selected.objecten_merged
    assert selected.helm_args == ["--set", "full=1", *SEAL, "--set", "x=y"]


@pytest.mark.usefixtures("fixed_sets")
def test_options_core_has_no_profile_sets():
    selected = deploy.options(full=False, extra=[])
    assert not selected.objecten_merged
    assert selected.helm_args == SEAL


def test_parser_passes_unknown_arguments_to_helm():
    args, extra = deploy.add_arguments(argparse.ArgumentParser()).parse_known_args(["--set", "a=b", "--full"])
    assert args.full
    assert extra == ["--set", "a=b"]


def test_jobs_are_every_job_in_the_render():
    render = manifests.Render(
        docs=[
            {"kind": "Job", "metadata": {"name": "openzaak-config"}},
            {"kind": "Job", "metadata": {"name": "pabc-migrations-1"}},
            {"kind": "ConfigMap", "metadata": {"name": "objecten-config"}},
        ],
        large_configmaps=[],
    )
    assert render.jobs == ["openzaak-config", "pabc-migrations-1"]


def test_unfinished_jobs_splits_running_and_failed():
    def job(name: str, condition: str | None) -> dict[str, object]:
        conditions = [{"type": condition, "status": "True"}] if condition else []
        return {"metadata": {"name": name}, "status": {"conditions": conditions}}

    jobs = [job("done", "Complete"), job("broken", "Failed"), job("busy", None)]
    names = ["done", "broken", "busy", "missing"]
    assert deploy.unfinished_jobs(jobs, names) == (["busy"], ["broken"])


def _doc(kind: str, name: str) -> Doc:
    return {"kind": kind, "metadata": {"name": name}}


def test_render_passes_helm_args_and_splits_out_crds(fake_run: FakeRun):
    crd, configmap = _doc("CustomResourceDefinition", "a.x"), _doc("ConfigMap", "c")
    fake_run.on("helm", "template", stdout=serialize_yaml_all([crd, configmap]))
    render = deploy.Options(helm_args=["--set", "a=b"]).render("-s", "templates/x.yaml")
    argv = fake_run.ran("helm", "template")[0]
    assert argv[-8:-2] == [*deploy.LOOKUP_ARGS, "--set", "a=b", "-s", "templates/x.yaml"]
    assert argv[-2] == "--values"
    assert ([manifests.name_of(doc) for doc in render.docs], render.crds[0]["kind"]) == (["c"], crd["kind"])


CRD = _doc("CustomResourceDefinition", "a.x")
RENDER = manifests.Render(
    docs=[
        {"apiVersion": "monitoring.coreos.com/v1", **_doc("ServiceMonitor", "m")},
        _doc("Deployment", "zac"),
        _doc("Job", "openzaak-config"),
    ],
    large_configmaps=[_doc("ConfigMap", "dashboards")],
    crds=[CRD],
)
OWN = manifests.Render(docs=[_doc("ConfigMap", "postgres-init")], large_configmaps=[])
RELEASES = [
    releases.Release(RELEASE_NAME, NAMESPACE, CHART_DIR, {}),
    releases.Release(releases.PODIUMD, NAMESPACE, CHART_DIR, {}),
]
STEPS = [
    (disk, "check"),
    (memory, "check"),
    (dependency, "sync"),
    (pki, "apply_trust"),
    (postgres, "prepare"),
    (gateway, "apply"),
    (waf, "apply"),
    (dns, "apply_hosts"),
    (deployed, "record"),
    (keycloak, "repair_default_client_scopes"),
    (openbao, "activate"),
    (provision, "remove_old_node_images"),
    (tunnel, "setup_tunnel"),
]


def test_apply_crds_gives_templated_crds_the_releases_ownership(fake_run: FakeRun, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(crds, "keycloak_version", lambda: None)
    definitions = [CRD, _doc("CustomResourceDefinition", "b.x")]
    render = manifests.Render(docs=[], large_configmaps=[], crds=definitions, templated_crds=["b.x"])
    deploy.apply_crds(render, releases.PODIUMD)
    applied = {manifests.name_of(doc): doc["metadata"] for doc in manifests.documents(fake_run.stdins[0] or "")}
    assert "labels" not in applied["a.x"]
    assert applied["b.x"]["labels"] == {"app.kubernetes.io/managed-by": "Helm"}
    assert applied["b.x"]["annotations"] == {
        "meta.helm.sh/release-name": releases.PODIUMD,
        "meta.helm.sh/release-namespace": NAMESPACE,
    }


def _job_status(condition: str) -> Doc:
    return {**_doc("Job", "openzaak-config"), "status": {"conditions": [{"type": condition, "status": "True"}]}}


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> Doc:
    """`kubectl get -o json` answers by resource: zac rolled out, the Job complete."""
    status = {"observedGeneration": 1, "replicas": 1, "updatedReplicas": 1, "readyReplicas": 1}
    answers: Doc = {
        "deployment": {
            "items": [{"kind": "Deployment", "metadata": {"name": "zac", "generation": 1}, "status": status}]
        },
        "job": {"items": [_job_status("Complete")]},
    }
    monkeypatch.setattr(kube, "get_json", lambda resource, *_args: answers[resource])
    return answers


@pytest.fixture
def renders(monkeypatch: pytest.MonkeyPatch) -> dict[str, manifests.Render]:
    """What Options.render_release and releases.installed return per release; a test replaces podiumd's."""
    found = {RELEASE_NAME: OWN, releases.PODIUMD: RENDER}
    monkeypatch.setattr(releases, "releases", lambda _args: RELEASES)
    monkeypatch.setattr(deploy.Options, "render_release", lambda _self, release, **_kwargs: found[release.name])
    monkeypatch.setattr(releases, "installed", lambda release: found[release.name])
    return found


@pytest.fixture
def called(
    request: pytest.FixtureRequest,
    fake_run: FakeRun,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> list[str]:
    """deploy()'s steps outside this module, its shown kubectl commands and its upgrades, in order; the CA exists."""
    request.getfixturevalue("fixed_sets")
    request.getfixturevalue("live")
    request.getfixturevalue("renders")
    steps: list[str] = []
    patch_all(monkeypatch, {(module, name): recorder(steps, name) for module, name in STEPS})
    patch_all(
        monkeypatch,
        {
            (kube, "kubectl_shown"): lambda *args, **_kwargs: steps.append(" ".join(args)),
            (releases, "upgrade"): lambda release, post: steps.append(f"upgrade {release.name} {post[-1]}"),
            (hosts, "chart_hosts"): lambda: ["zac.local"],
            (pki, "CA_CERT"): tmp_path / "ca.crt",
            (crds, "keycloak_version"): lambda: None,
            (deployed, "last_digests"): dict,
            (deployed, "last_revisions"): dict,
            (releases, "deployed_revision"): lambda _release: "1",
            (openbao, "is_unsealed"): bool,
            (provision, "chart_images"): list,
            (replicas, "is_on"): bool,
        },
    )
    pki.CA_CERT.write_text("")
    fake_run.on("kubectl", "get", f"namespace/{OLD_NAMESPACE}", returncode=1)
    fake_run.on("kubectl", "create", "namespace", stdout="kind: Namespace\n")
    return steps


def _deploy() -> None:
    deploy.deploy(full=False, extra=[])


def test_deploy_runs_every_step_in_order(fake_run: FakeRun, called: list[str]):
    _deploy()
    assert called == [
        "check",
        "check",
        "sync",
        "apply_trust",
        "prepare",
        "apply",
        "apply",
        "apply_hosts",
        "apply --server-side --force-conflicts -f -",
        "wait --for=condition=Established crd/a.x --timeout=60s",
        f"delete job openzaak-config -n {NAMESPACE} --ignore-not-found --wait=false",
        f"upgrade {RELEASE_NAME} --ca-trust",
        f"upgrade {releases.PODIUMD} --ca-trust",
        "record",
        "repair_default_client_scopes",
        "activate",
        "remove_old_node_images",
        "setup_tunnel",
    ]
    assert fake_run.calls == [
        ["kubectl", "get", f"namespace/{OLD_NAMESPACE}", "-n", NAMESPACE],
        ["kubectl", "create", "namespace", NAMESPACE, "--dry-run=client", "-o", "yaml"],
        ["kubectl", "apply", "-f", "-"],
        ["kubectl", "get", "deployment/zac", "-n", NAMESPACE],
    ]
    assert fake_run.stdins[2] == "kind: Namespace\n"


def test_deploy_switches_replicas_off_after_a_missed_off(called: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(replicas, "is_on", lambda: True)
    monkeypatch.setattr(replicas, "switch", lambda *, on, **_selected: called.append(f"switch on={on}"))
    _deploy()
    assert called[called.index(f"upgrade {releases.PODIUMD} --ca-trust") + 1] == "switch on=False"


def test_deploy_installs_without_kiss_website_first_while_its_hook_is_blocked(
    called: list[str], monkeypatch: pytest.MonkeyPatch
):
    reasons = iter(["Service kiss-es-http does not exist yet"])
    monkeypatch.setattr(kiss, "website_hook_blocked", lambda _render: next(reasons, ""))
    helm_args: list[list[str]] = []
    monkeypatch.setattr(releases, "releases", lambda args: helm_args.append(args) or RELEASES)
    _deploy()
    assert [kiss.WEBSITE_OFF[1] in args for args in helm_args] == [False, True, False]
    assert called.count(f"upgrade {releases.PODIUMD} --ca-trust") == 2


def test_deploy_refreshes_images_with_a_changed_digest_before_the_upgrades(
    called: list[str], monkeypatch: pytest.MonkeyPatch, renders: dict[str, manifests.Render]
):
    pinned = f"a/app:1@sha256:{'b' * 64}"
    renders[releases.PODIUMD] = replace(RENDER, pinned_images=[pinned])
    monkeypatch.setattr(provision, "stale_images", lambda images: images)
    monkeypatch.setattr(provision, "refresh_images", lambda images: called.append(f"refresh {' '.join(images)}"))
    _deploy()
    assert called.index(f"refresh {pinned}") < called.index(f"upgrade {releases.PODIUMD} --ca-trust")


def test_deploy_refuses_the_namespace_of_the_kubectl_apply_deploys(fake_run: FakeRun, called: list[str]):
    fake_run.on("kubectl", "get", f"namespace/{OLD_NAMESPACE}")
    with pytest.raises(process.UserError, match=r"reset-namespace"):
        _deploy()
    assert "apply_trust" not in called


@pytest.mark.usefixtures("called")
def test_deploy_fails_on_a_failed_job(live: Doc):
    live["job"]["items"] = [_job_status("Failed")]
    with pytest.raises(process.UserError, match=r"^Job\(s\) failed: openzaak-config: "):
        _deploy()


@pytest.mark.usefixtures("called", "poll_once")
def test_deploy_names_stuck_workloads_and_running_jobs_on_timeout(live: Doc):
    live["job"]["items"] = [{"metadata": {"name": "openzaak-config"}, "status": {}}]
    live["deployment"]["items"][0]["status"]["readyReplicas"] = 0
    with pytest.raises(process.UserError, match=r"not rolled out: deployment/zac; running: openzaak-config$"):
        _deploy()


@pytest.mark.usefixtures("called", "poll_once")
def test_deploy_names_a_held_zac_on_timeout(fake_run: FakeRun, live: Doc, renders: dict[str, manifests.Render]):
    zac = {**_doc("Deployment", "zac"), "spec": {"replicas": 1}}
    renders[releases.PODIUMD] = manifests.Render(docs=[zac, _doc("Job", "openzaak-config")], large_configmaps=[])
    fake_run.on("kubectl", "get", "deployment/zac", returncode=1)
    live["job"]["items"] = [{"metadata": {"name": "openzaak-config"}, "status": {}}]
    with pytest.raises(process.UserError, match=r"running: openzaak-config; deployment/zac still at 0 replicas"):
        _deploy()


def test_hold_zac_leaves_an_existing_or_missing_zac_alone(fake_run: FakeRun):
    render = manifests.Render(docs=[_doc("Job", "openzaak-config")], large_configmaps=[])
    fake_run.on("kubectl", "get", "deployment/zac", returncode=1)
    assert deploy.hold_zac(render) == []
    zac = {**_doc("Deployment", "zac"), "spec": {"replicas": 1}}
    render = manifests.Render(docs=[zac, _doc("Job", "openzaak-config")], large_configmaps=[])
    fake_run.on("kubectl", "get", "deployment/zac")
    assert (deploy.hold_zac(render), zac["spec"]["replicas"]) == ([], 1)


def test_hold_zac_holds_a_new_zac_for_podiumds_revision_named_job(fake_run: FakeRun):
    zac = {**_doc("Deployment", "zac"), "spec": {"replicas": 1}}
    render = manifests.Render(docs=[zac, _doc("Job", "openzaak-config-3")], large_configmaps=[])
    fake_run.on("kubectl", "get", "deployment/zac", returncode=1)
    assert deploy.hold_zac(render) == [1]


def test_zac_jobs_match_names_with_a_suffix():
    names = ["openzaak-config-3", "create-required-catalogi-job-0123456789", "openzaak-configure", "objecten-config"]
    assert deploy.zac_jobs(names) == ["openzaak-config-3", "create-required-catalogi-job-0123456789"]


def test_deploy_needs_the_local_ca(called: list[str]):
    pki.CA_CERT.unlink()
    with pytest.raises(process.UserError, match=r"^no local CA"):
        _deploy()
    assert "apply_trust" not in called


def test_render_falls_back_to_plain_helm_template_without_the_crds(fake_run: FakeRun):
    configmap = _doc("ConfigMap", "c")
    fake_run.on("helm", "template", stdout=serialize_yaml_all([configmap]))
    server = ("helm", "template", RELEASE_NAME, str(CHART_DIR), "-n", NAMESPACE, "--include-crds", *deploy.LOOKUP_ARGS)
    fake_run.on(*server, returncode=1, stderr="no matches for kind; ensure CRDs are installed first")
    assert [manifests.name_of(doc) for doc in deploy.Options().render().docs] == [manifests.name_of(configmap)]
    calls = fake_run.ran("helm", "template")
    assert "--dry-run=server" in calls[0]
    assert "--dry-run=server" not in calls[-1]


def test_render_without_lookup_runs_one_plain_helm_template(fake_run: FakeRun):
    fake_run.on("helm", "template", stdout=serialize_yaml_all([_doc("ConfigMap", "c")]))
    deploy.Options().render("-s", "templates/x.yaml", lookup=False)
    calls = fake_run.ran("helm", "template")
    assert len(calls) == 1
    assert "--dry-run=server" not in calls[0]


@pytest.mark.usefixtures("called", "poll_once")
def test_deploy_names_a_workload_not_created_yet_as_stuck(live: Doc):
    live["deployment"]["items"] = []
    with pytest.raises(process.UserError, match=r"not rolled out: deployment/zac;"):
        _deploy()


@pytest.mark.parametrize(
    ("ready", "log", "state"),
    [(1, "", "ready"), (0, "WFLYCTL0080: Failed services", "failed"), (0, "WFLYSRV0049: starting", None)],
)
def test_zac_state(fake_run: FakeRun, ready: int, log: str, state: str | None):
    status = {"observedGeneration": 1, "replicas": 1, "updatedReplicas": 1, "readyReplicas": ready}
    zac = {"kind": "Deployment", "metadata": {"name": "zac", "generation": 1}, "status": status}
    fake_run.on("kubectl", "get", "deployment/zac", stdout=json.dumps(zac))
    fake_run.on("kubectl", "logs", stdout=log)
    assert deploy.zac_state() == state


@pytest.mark.usefixtures("called")
def test_deploy_restarts_zac_once_when_its_boot_failed(live: Doc, monkeypatch: pytest.MonkeyPatch):
    zac = live["deployment"]["items"][0]
    zac["status"]["readyReplicas"] = 0
    restarts: list[str] = []

    def restart_zac() -> None:
        restarts.append("zac")
        zac["status"]["readyReplicas"] = 1

    monkeypatch.setattr(deploy, "has_zac_boot_failed", lambda: True)
    monkeypatch.setattr(deploy, "restart_zac", restart_zac)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    _deploy()
    assert restarts == ["zac"]


@pytest.mark.parametrize("name", deploy.ZAC_JOBS)
@pytest.mark.usefixtures("called")
def test_deploy_restarts_zac_only_after_its_jobs_completed(
    live: Doc,
    monkeypatch: pytest.MonkeyPatch,
    renders: dict[str, manifests.Render],
    name: str,
):
    zac = live["deployment"]["items"][0]
    zac["status"]["readyReplicas"] = 0
    jobs = {manifests.name_of(item): item for item in live["job"]["items"]}
    if name not in jobs:
        jobs[name] = {**_job_status("Complete"), "metadata": {"name": name}}
        live["job"]["items"].append(jobs[name])
        renders[releases.PODIUMD] = manifests.Render(docs=[*RENDER.docs, _doc("Job", name)], large_configmaps=[])
    job = jobs[name]
    complete = job["status"]
    job["status"] = {}
    events: list[str] = []
    answer = kube.get_json

    def get_json(resource: str, *args: str) -> Doc:
        if resource == "job":
            events.append("poll")
            if events.count("poll") == 3:
                job["status"] = complete
        return answer(resource, *args)

    def restart_zac() -> None:
        events.append("restart")
        zac["status"]["readyReplicas"] = 1

    monkeypatch.setattr(kube, "get_json", get_json)
    monkeypatch.setattr(deploy, "has_zac_boot_failed", lambda: True)
    monkeypatch.setattr(deploy, "restart_zac", restart_zac)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    _deploy()
    assert events.index("restart") == 3


def test_deploy_starts_zac_on_a_fresh_install_only_after_its_jobs_finished(
    fake_run: FakeRun,
    called: list[str],
    live: Doc,
    monkeypatch: pytest.MonkeyPatch,
    renders: dict[str, manifests.Render],
):
    zac = {**_doc("Deployment", "zac"), "spec": {"replicas": 1}}
    renders[releases.PODIUMD] = manifests.Render(docs=[zac, _doc("Job", "openzaak-config")], large_configmaps=[])
    fake_run.on("kubectl", "get", "deployment/zac", returncode=1)
    job = live["job"]["items"][0]
    complete = job["status"]
    job["status"] = {}
    answer = kube.get_json

    def get_json(resource: str, *args: str) -> Doc:
        if resource == "job":
            called.append("poll")
            if called.count("poll") == 2:
                job["status"] = complete
        return answer(resource, *args)

    monkeypatch.setattr(kube, "get_json", get_json)
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    _deploy()
    assert f"upgrade {releases.PODIUMD} --hold-zac" in called
    scale = f"scale deployment/zac --replicas=1 -n {NAMESPACE}"
    after = called[called.index("activate") + 1 :]
    assert after[:3] == ["poll", "poll", scale]


def test_deploy_upgrades_only_releases_whose_render_changed(called: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(releases, "digest", lambda render, _post: "own" if render is OWN else "podiumd-new")
    monkeypatch.setattr(deployed, "last_digests", lambda: {RELEASE_NAME: "own", releases.PODIUMD: "podiumd-old"})
    _deploy()
    assert [step for step in called if step.startswith("upgrade")] == [f"upgrade {releases.PODIUMD} --ca-trust"]
    assert f"delete job openzaak-config -n {NAMESPACE} --ignore-not-found --wait=false" in called


def test_deploy_skips_unchanged_releases_and_an_unsealed_vaults_activation(
    called: list[str], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(releases, "digest", lambda _render, _post: "same")
    monkeypatch.setattr(deployed, "last_digests", lambda: {RELEASE_NAME: "same", releases.PODIUMD: "same"})
    monkeypatch.setattr(openbao, "is_unsealed", lambda: True)
    _deploy()
    assert not [step for step in called if step.startswith(("upgrade", "delete", "apply --server-side"))]
    assert "activate" not in called
    assert "record" in called


def test_deploy_every_release_upgrades_unchanged_ones(called: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(releases, "digest", lambda _render, _post: "same")
    monkeypatch.setattr(deployed, "last_digests", lambda: {RELEASE_NAME: "same", releases.PODIUMD: "same"})
    deploy.deploy(full=False, extra=[], every=True)
    assert [step for step in called if step.startswith("upgrade")] == [
        f"upgrade {RELEASE_NAME} --ca-trust",
        f"upgrade {releases.PODIUMD} --ca-trust",
    ]


def test_deploy_upgrades_a_release_without_a_deployed_revision(called: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(releases, "digest", lambda _render, _post: "same")
    monkeypatch.setattr(deployed, "last_digests", lambda: {RELEASE_NAME: "same", releases.PODIUMD: "same"})
    monkeypatch.setattr(releases, "deployed_revision", lambda release: "1" if release.name == RELEASE_NAME else "")
    _deploy()
    assert [step for step in called if step.startswith("upgrade")] == [f"upgrade {releases.PODIUMD} --ca-trust"]


def test_deploy_upgrades_a_release_rolled_back_since_the_last_deploy(
    called: list[str], monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(releases, "digest", lambda _render, _post: "same")
    monkeypatch.setattr(deployed, "last_digests", lambda: {RELEASE_NAME: "same", releases.PODIUMD: "same"})
    monkeypatch.setattr(deployed, "last_revisions", lambda: {RELEASE_NAME: "1", releases.PODIUMD: "3"})
    _deploy()
    assert [step for step in called if step.startswith("upgrade")] == [f"upgrade {releases.PODIUMD} --ca-trust"]


def test_taken_over_is_what_podiumd_installed_drops_and_this_chart_renders():
    own = manifests.Render(docs=[_doc("Ingress", "objecttypen"), _doc("Service", "kept")], large_configmaps=[])
    new = manifests.Render(docs=[_doc("Service", "kept")], large_configmaps=[])
    installed = manifests.Render(docs=[_doc("Ingress", "objecttypen"), _doc("Service", "kept")], large_configmaps=[])
    assert deploy.taken_over(own, new, installed) == ["Ingress/objecttypen"]


def test_deploy_deletes_what_this_chart_takes_over_and_upgrades_its_release_again(
    called: list[str], renders: dict[str, manifests.Render], monkeypatch: pytest.MonkeyPatch
):
    ingress = _doc("Ingress", "objecttypen")
    renders[RELEASE_NAME] = manifests.Render(docs=[*OWN.docs, ingress], large_configmaps=[])
    old = manifests.Render(docs=[*RENDER.docs, ingress], large_configmaps=[])
    monkeypatch.setattr(releases, "installed", lambda release: old if release.name == releases.PODIUMD else OWN)
    _deploy()
    upgrades = [step for step in called if step.startswith(("upgrade", "delete Ingress"))]
    assert upgrades == [
        f"delete Ingress/objecttypen -n {NAMESPACE} --ignore-not-found",
        f"upgrade {RELEASE_NAME} --ca-trust",
        f"upgrade {releases.PODIUMD} --ca-trust",
        f"upgrade {RELEASE_NAME} --ca-trust",
    ]


def test_deploy_imports_the_objecttypes_before_the_edge_routes_objecttypen_to_objecten(
    called: list[str], monkeypatch: pytest.MonkeyPatch
):
    classic = manifests.Render(
        docs=[*RENDER.docs, _doc("Deployment", "objecten"), _doc("Deployment", "objecttypen")], large_configmaps=[]
    )
    answers = iter([classic, RENDER])  # before the upgrade, then after it
    monkeypatch.setattr(
        releases, "installed", lambda release: next(answers) if release.name == releases.PODIUMD else OWN
    )
    monkeypatch.setattr(objecten, "import_objecttypes", lambda: called.append("import_objecttypes"))
    _deploy()
    assert called.index("import_objecttypes") < called.index("apply")


def test_rollout_reports_each_workload_and_job_once_it_settles(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    clock = iter([1075.2, 1140.0])
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    rollout = deploy.Rollout(["deployment/zac", "deployment/openzaak"], ["openzaak-config"], [], start=1000.0)
    rollout.report({"deployment/zac", "job/openzaak-config"})
    rollout.report({"deployment/zac"})
    rollout.report(set())
    assert capsys.readouterr().out == (
        "1 of 3 workloads and Jobs already settled.\n"
        "  job/openzaak-config finished after 75 s\n"
        "  deployment/zac rolled out after 140 s\n"
    )
