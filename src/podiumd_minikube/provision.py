"""Creates the minikube cluster this chart deploys to.

Starts minikube with Cilium, installs NGINX Gateway Fabric (the edge) and cert-manager
(with the local CA issuer), fetches the dependencies and loads every image the chart can
reference: minikube's inner Docker has no internet access.
"""

import functools
import os
import sys
import tempfile

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

from podiumd_minikube import chart
from podiumd_minikube import cni
from podiumd_minikube import dependency
from podiumd_minikube import disk
from podiumd_minikube import edge_access
from podiumd_minikube import gateway
from podiumd_minikube import kube
from podiumd_minikube import lock
from podiumd_minikube import manifests
from podiumd_minikube import memory
from podiumd_minikube import pki
from podiumd_minikube import polling
from podiumd_minikube import process
from podiumd_minikube import releases
from podiumd_minikube import waf
from podiumd_minikube.paths import PROFILE

if TYPE_CHECKING:
    from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import parse_yaml
from podiumd_minikube.objects import serialize_yaml
from podiumd_minikube.objects import serialize_yaml_all

# Fully parallel loads once filled /tmp on the host.
BATCH_SIZE = 6
# Concurrent NODE_IMPORTs: 5 took 87 s for 70 images, 3 took 102 s, 1 took 136 s.
# Parallel `minikube image load`s lost images without an error; load_images warns of missing ones.
IMPORT_WORKERS = 5
# Images are amd64-only; on Apple Silicon only the workload images are forced to it,
# never the node (minikube copies host-arch binaries into it).
PLATFORM = "linux/amd64"
# Laptop budget per static pod. GOGC=50 collects at 1.5x the live heap instead of 2x,
# kube-apiserver's 25 at 1.25x. kube-apiserver has no container limit for
# limit_runtimes' GOMEMLIMIT: its live heap grows from about 450 to 760 MiB over a
# day of deploys, and without a limit the Go runtime keeps the freed heap (RSS up to
# 1.5 GiB). The limit must stay above 1.5x that heap: at 700MiB it collected six
# times a second (3 cores).
CONTROL_PLANE_ENV = {
    "kube-apiserver": {"GOGC": "25", "GOMEMLIMIT": "1200MiB", **memory.GO_NO_HUGE_PAGES},
    "etcd": {"GOGC": "50", **memory.GO_NO_HUGE_PAGES},
    "kube-controller-manager": {"GOGC": "50", **memory.GO_NO_HUGE_PAGES},
    "kube-scheduler": memory.GO_NO_HUGE_PAGES,
}
# The node's Go daemons are systemd services, not static pods; a drop-in sets their env.
NODE_SERVICES = ("containerd", "kubelet")
NODE_SERVICE_ENV = {"GOGC": "50", **memory.GO_NO_HUGE_PAGES}
NODE_SERVICE_DROP_IN = "/etc/systemd/system/{}.service.d/20-podiumd-minikube.conf"
# The node keeps its journal in /run, a tmpfs counted as node memory (90 MiB seen).
JOURNALD_DROP_IN = "/etc/systemd/journald.conf.d/20-podiumd-minikube.conf"
JOURNALD_CONFIG = "[Journal]\nRuntimeMaxUse=16M\n"
STATIC_PODS = "/etc/kubernetes/manifests"
CONTROL_PLANE_TIMEOUT = 300
KUBELET_CONFIG = "/var/lib/kubelet/config.yaml"
# The node's resolv.conf without its search domains: pods would inherit the laptop's
# (DHCP, VPN), and musl stops at a "no data" answer for <name>.<that domain>.
POD_RESOLV_CONF = "/etc/kubernetes/pod-resolv.conf"
# minikube's 100 never removes an image; 85/80 are the kubelet's defaults. Images loaded from the
# host that the kubelet removes come back from their registry.
KUBELET_SETTINGS = {
    "resolvConf": POD_RESOLV_CONF,
    "imageGCHighThresholdPercent": 85,
    "imageGCLowThresholdPercent": 80,
}


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


# A fresh --full deploy holds about 130 pods, finished Job pods included; at the kubelet's default
# 110 Postgres waited 63 s with "Too many pods", and everything else waits for Postgres.
MAX_PODS = 150


def start_minikube(cpus: int, memory_mb: int) -> None:
    """Start the profile with the docker driver and Cilium, or check the running one's memory."""
    cni_manifest = cni.write_manifest()
    if process.succeeds(["minikube", "status", "-p", PROFILE]):
        print(f"minikube profile {PROFILE!r} is already running - leaving it as-is.")
        print("(delete it first with podiumd-minikube teardown-cluster if you want a genuinely fresh start)")
        memory.check(full=True)
        return
    print(f"Starting minikube (cpus={cpus}, memory={memory_mb}MB)...")
    # Without --driver=docker minikube silently falls back to qemu2.
    process.run(
        ["minikube", "start", "-p", PROFILE, "--driver=docker", f"--cpus={cpus}", f"--memory={memory_mb}",
         f"--cni={cni_manifest}", *cni.START_ARGS, f"--extra-config=kubelet.max-pods={MAX_PODS}"],
        capture=False,
    )  # fmt: skip


def cpuset_args(cpus: int, host_cpus: int) -> list[str]:
    """`--cpuset-cpus` for the first cpus host CPUs, or nothing when the host has no more."""
    return [f"--cpuset-cpus=0-{cpus - 1}"] if cpus < host_cpus else []


def default_cpus(host_cpus: int) -> int:
    """Return the node's CPUs: 2 to 8; above 4 host CPUs, a quarter of them (at least 2) stays free."""
    return max(2, min(8, host_cpus - max(2, host_cpus // 4)))


def _nothing() -> None:
    """Do nothing: start_node's default while_starting."""


def start_node(while_starting: Callable[[], None] = _nothing) -> None:
    """start_minikube sized from MINIKUBE_CPUS (default: default_cpus) and memory.py, then requires its kubectl context.

    while_starting runs once containerd has its tuning, beside the waits for Cilium and the control plane.
    """
    host_cpus = memory.host_cpus()
    cpus = _env_int("MINIKUBE_CPUS", default_cpus(host_cpus))
    start_minikube(cpus, memory.wanted())
    # The docker driver applies --memory but not --cpus on Linux (seen: NanoCpus 0). A CPU
    # quota alone still shows every host CPU to nproc, nginx's worker_processes auto and
    # GOMAXPROCS; the cpuset makes them see `cpus` (seen: 24 nginx workers).
    process.run(["docker", "update", f"--cpus={cpus}", *cpuset_args(cpus, host_cpus), PROFILE])
    control_plane = tune_control_plane()
    services = tune_node_services()
    # The kubelet reported restarted static pods up to 100 s late (etcd); a restarted one at once.
    if (tune_kubelet() or control_plane) and "kubelet" not in services:
        services.append("kubelet")
    restart_node_services(services)
    with ThreadPoolExecutor(max_workers=1) as pool:
        started = pool.submit(while_starting)
        # The restarted kube-apiserver refuses connections until it is ready.
        wait_for_control_plane(control_plane)
        cni.apply()
        started.result()


def with_control_plane_env(manifest: str) -> str | None:
    """Return the static pod manifest with CONTROL_PLANE_ENV on its container; None when it has them already."""
    pod: Doc = parse_yaml(manifest) or {}
    wanted = CONTROL_PLANE_ENV[pod["metadata"]["name"]]
    container = pod["spec"]["containers"][0]
    before: list[Doc] = list(container.get("env") or [])
    kept = [item for item in before if item.get("name") not in wanted]
    added = [{"name": name, "value": value} for name, value in wanted.items()]
    container["env"] = [*kept, *added]
    current = {item["name"]: item.get("value") for item in before if item.get("name") in wanted}
    unchanged = current == wanted
    return None if unchanged else serialize_yaml(pod, sort_keys=False)


def _is_tuned_and_ready(name: str) -> bool:
    try:
        pod = kube.get_json("pod", "-n", "kube-system", f"{name}-{PROFILE}")
    except process.ProcessError:
        return False
    env_items: list[Doc] = pod["spec"]["containers"][0].get("env") or []
    env = {item["name"]: item.get("value") for item in env_items}
    statuses: list[Doc] = pod["status"].get("containerStatuses") or []
    wanted = CONTROL_PLANE_ENV[name]
    tuned = all(env.get(key) == value for key, value in wanted.items())
    return tuned and bool(statuses) and all(status.get("ready") for status in statuses)


def _write_node_file(path: str, content: str, mode: str) -> None:
    """Write content to path on the node, staged and renamed: the kubelet would read a half-written file."""
    name = Path(path).name
    staged = f"/etc/kubernetes/.{name}"
    with tempfile.TemporaryDirectory() as directory:
        local = Path(directory) / name
        local.write_text(content, encoding="utf-8")
        process.run(["minikube", "cp", "-p", PROFILE, str(local), staged])
    directory = str(Path(path).parent)
    kube.node(
        f"sudo chown root:root {staged} && sudo chmod {mode} {staged}"
        f" && sudo mkdir -p {directory} && sudo mv {staged} {path}"
    )


def nameservers_only(resolv_conf: str) -> str:
    """resolv_conf's nameserver lines."""
    lines = (line.strip() for line in resolv_conf.splitlines())
    return "".join(f"{line}\n" for line in lines if line.startswith("nameserver "))


def tuned_kubelet_config(current: str) -> str | None:
    """Return the kubelet configuration current with KUBELET_SETTINGS; None when it has them already."""
    parsed: Doc = parse_yaml(current) or {}
    if all(parsed.get(key) == value for key, value in KUBELET_SETTINGS.items()):
        return None
    parsed.update(KUBELET_SETTINGS)
    return serialize_yaml(parsed, sort_keys=False)


def tune_kubelet() -> bool:  # noqa: FNE005 - changes the kubelet configuration
    """Write POD_RESOLV_CONF and KUBELET_SETTINGS; whether KUBELET_CONFIG changed (minikube start rewrites it).

    Pods started before keep their search domains until they restart.
    """
    wanted = nameservers_only(kube.node("cat /etc/resolv.conf"))
    if kube.node(f"cat {POD_RESOLV_CONF} 2>/dev/null || true").strip() != wanted.strip():
        _write_node_file(POD_RESOLV_CONF, wanted, mode="644")
    config = tuned_kubelet_config(kube.node(f"sudo cat {KUBELET_CONFIG}"))
    if config is None:
        return False
    _write_node_file(KUBELET_CONFIG, config, mode="644")
    print(f"The kubelet gets resolvConf {POD_RESOLV_CONF} (no search domains of the laptop) and image GC at 85%.")
    return True


def service_drop_in(env: dict[str, str]) -> str:
    """Return a systemd drop-in that adds env to its service."""
    lines = ["[Service]", *(f"Environment={name}={value}" for name, value in env.items())]
    return "".join(f"{line}\n" for line in lines)


def node_drop_ins() -> dict[str, tuple[str, str]]:
    """Service -> (drop-in path, content) that tune_node_services writes."""
    env = service_drop_in(NODE_SERVICE_ENV)
    return {
        **{service: (NODE_SERVICE_DROP_IN.format(service), env) for service in NODE_SERVICES},
        "systemd-journald": (JOURNALD_DROP_IN, JOURNALD_CONFIG),
    }


def tune_node_services() -> list[str]:
    """Write node_drop_ins(); return the services whose drop-in changed."""
    changed: list[str] = []
    for service, (path, wanted) in node_drop_ins().items():
        if kube.node(f"cat {path} 2>/dev/null || true").strip() == wanted.strip():
            continue
        _write_node_file(path, wanted, mode="644")
        changed.append(service)
    return changed


def restart_node_services(names: list[str]) -> None:
    """Restart the node services names (containers outlive containerd)."""
    if not names:
        return
    print(f"Restarting {', '.join(names)}...")
    kube.node(f"sudo systemctl daemon-reload && sudo systemctl restart {' '.join(names)}")


def tune_control_plane() -> list[str]:
    """Add CONTROL_PLANE_ENV to the static pods; return the changed ones (minikube start rewrites their files)."""
    changed: list[str] = []
    for name in CONTROL_PLANE_ENV:
        path = f"{STATIC_PODS}/{name}.yaml"
        tuned = with_control_plane_env(kube.node(f"sudo cat {path}"))
        if tuned is None:
            continue
        _write_node_file(path, tuned, mode="600")
        changed.append(name)
    if changed:
        print(f"Restarting {', '.join(changed)} with {[CONTROL_PLANE_ENV[name] for name in changed]}...")
    return changed


def wait_for_control_plane(changed: list[str]) -> None:
    """Wait until the static pods changed run with CONTROL_PLANE_ENV and are ready."""
    for name in changed:
        if not polling.wait_until(
            functools.partial(_is_tuned_and_ready, name), timeout=CONTROL_PLANE_TIMEOUT, interval=5
        ):
            msg = f"{name} not ready {CONTROL_PLANE_TIMEOUT}s after its env change: see `minikube logs -p {PROFILE}`"
            raise process.UserError(msg)


# Streamed into the node's containerd through the docker driver's container: no copy and no ssh
# (1 s for 712 MB, against 4 s with minikube cp + ssh and 7 s with `minikube image load`).
# --discard-unpacked-layers: without it the node keeps each layer packed beside its snapshot
# (21 GB for --full); containerd's discard_unpacked_layers covers only what the kubelet pulls.
NODE_IMPORT = [
    "docker", "exec", "-i", PROFILE,
    "ctr", "-n", "k8s.io", "images", "import", "--local", "--discard-unpacked-layers", "--platform", PLATFORM, "-",
]  # fmt: skip


def _repository(image: str) -> str:
    """image's repository without its tag and Docker Hub's implicit prefixes."""
    name = image.rpartition(":")[0] if ":" in image.rpartition("/")[2] else image
    return name.removeprefix("docker.io/").removeprefix("library/")


def _tagged(image: str) -> str:
    """image as repository:tag without Docker Hub's implicit prefixes."""
    return f"{_repository(image)}:{image.rpartition(':')[2]}"


def old_tags(images: list[str], local: list[str]) -> list[str]:
    """Return the local images (repository:tag) of images' repositories with a tag images do not use."""
    wanted = {_tagged(image) for image in images}
    repositories = {_repository(image) for image in images}
    return [
        image
        for image in local
        if not image.endswith(":<none>") and _repository(image) in repositories and _tagged(image) not in wanted
    ]


def _names(entry: "Doc", key: str) -> list[str]:
    names: list[str] = entry.get(key) or []
    return names


def old_node_images(references: list[str], listed: "list[Doc]", used: set[str]) -> list[str]:
    """Return one name per unused `crictl images` entry listed whose names are all old_tags of references.

    `crictl rmi <name>` removes the image with all its tags. An entry without tags counts by its digests.
    """
    repositories = {_repository(image) for image in references}
    old: list[str] = []
    for entry in listed:
        tags = _names(entry, "repoTags")
        untagged = [digest.partition("@")[0] for digest in _names(entry, "repoDigests")]
        stale = (
            old_tags(references, tags) == tags
            if tags
            else bool({_repository(name) for name in untagged} & repositories)
        )
        if entry["id"] not in used and stale:
            old.append((tags or _names(entry, "repoDigests"))[0])
    return old


def _remove_old_node_images(references: list[str]) -> None:
    used = {container["imageRef"] for container in kube.crictl("ps", "-a")["containers"]}
    old = old_node_images(references, kube.crictl("images")["images"], used)
    if old:
        print(f"Removing {len(old)} older image(s) of this chart's repositories from the node.")
        kube.node(" ".join(["sudo", "crictl", "rmi", *old]))


def remove_old_node_images(references: list[str]) -> None:
    """Remove the node's images of references' repositories under another tag that no container uses."""
    try:
        _remove_old_node_images(references)
    except process.ProcessError as error:
        print(f"WARNING: older images stay on the node: {error}", file=sys.stderr)


def remove_old_tags(images: list[str]) -> None:
    """Remove the host's older tags of images' repositories; an image a container uses stays (docker rmi refuses)."""
    local = process.output(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"]).split()
    old = old_tags(images, local)
    if old:
        print(f"Removing {len(old)} older image tag(s) of this chart's repositories from the host: {' '.join(old)}")
        process.run(["docker", "rmi", *old], check=False)


def remove_old_images(references: list[str]) -> None:
    """Remove older tags of references' repositories from the host and the node."""
    remove_old_tags(references)
    remove_old_node_images(references)


def chart_images() -> list[str]:
    """Images of a render with every profile and monitoring-logging on, digests stripped."""
    text = releases.umbrella_template(*chart.everything_args())
    return manifests.images(manifests.strip_image_digests(text))


def missing_images(wanted: list[str], loaded: list[str]) -> list[str]:
    """Return the wanted images that no line of loaded (`minikube image ls`) ends with."""
    return [image for image in wanted if not any(line.endswith(image) for line in loaded)]


def is_cached(image: str) -> bool:
    """Whether the host's Docker has image for PLATFORM: its tags are pinned, so no pull is needed."""
    result = process.run(["docker", "image", "inspect", image, "--format", "{{.Os}}/{{.Architecture}}"], check=False)
    return result.returncode == 0 and result.stdout.strip() == PLATFORM


def _pull(image: str) -> process.ProcessError | None:
    result = process.run(["docker", "pull", "--platform", PLATFORM, image], check=False, capture=False)
    return None if result.returncode == 0 else process.ProcessError(["docker", "pull", image], result.returncode, "")


def _tarball(directory: str, image: str) -> str:
    name = image.replace("/", "_").replace(":", "_")
    return str(Path(directory) / f"{name}.tar")


def _save(directory: str, image: str) -> process.ProcessError | None:
    """Save image to its tarball in directory: loading by reference looks up the node's arch and fail."""
    try:
        process.run(["docker", "save", "--platform", PLATFORM, image, "-o", _tarball(directory, image)])
    except process.ProcessError as error:
        return error
    return None


def _load(directory: str, image: str) -> process.ProcessError | None:
    try:
        process.run(["sh", "-c", '"$@" < "$0"', _tarball(directory, image), *NODE_IMPORT])
    except process.ProcessError as error:
        return error
    return None


def _in_batches(
    images: list[str],
    label: str,
    action: Callable[[str], process.ProcessError | None],
    workers: int = BATCH_SIZE,
) -> list[str]:
    """Run action on images; return those it succeeded for."""
    done: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for image, error in zip(images, pool.map(action, images), strict=True):
            if error:
                print(f"WARNING: {label} {image} failed: {error}", file=sys.stderr)
            else:
                done.append(image)
    return done


def _import(images: list[str]) -> None:
    """Load the host's images into minikube."""
    print(f"Loading batch into minikube: {' '.join(images)}")
    with tempfile.TemporaryDirectory() as directory:
        # Saves in parallel: 6 s for 701 MB each.
        saved = _in_batches(images, "saving", functools.partial(_save, directory))
        _in_batches(saved, "loading", functools.partial(_load, directory), workers=IMPORT_WORKERS)


# (tags, repository@digest references) of one image
ImageNames = tuple[list[str], list[str]]


def _digests_by_tag(lines: list[ImageNames]) -> dict[str, set[str]]:
    """repository:tag (as _repository) -> its sha256 digests, from (tags, repository@digest references) pairs."""
    found: dict[str, set[str]] = {}
    for tags, references in lines:
        for tag in tags:
            key = f"{_repository(tag)}:{tag.rpartition(':')[2]}"
            found.setdefault(key, set()).update(reference.rpartition("@")[2] for reference in references)
    return found


def stale_images(pinned: list[str]) -> list[str]:
    """Return the pinned images (repository:tag@sha256:...) whose tag the node holds for another digest.

    An image loaded from the host has no digest on the node: the host's tag tells which one it was.
    """
    if not pinned:
        return []
    listed = kube.crictl("images", "--digests")
    names: list[ImageNames] = [(image["repoTags"], image.get("repoDigests") or []) for image in listed["images"]]
    node = _digests_by_tag(names)
    host_lines = process.output(
        ["docker", "images", "--digests", "--format", "{{.Repository}}:{{.Tag}} {{.Repository}}@{{.Digest}}"]
    )
    host_pairs = [line.split() for line in host_lines.splitlines()]
    host = _digests_by_tag([([tag], [reference]) for tag, reference in host_pairs])
    stale: list[str] = []
    for image in pinned:
        tagged, _, digest = image.partition("@")
        key = f"{_repository(tagged)}:{tagged.rpartition(':')[2]}"
        # A tag the node lacks: the kubelet pulls it.
        if key in node and digest not in (node[key] or host.get(key, set())):
            stale.append(image)
    return stale


def refresh_images(stale: list[str]) -> None:
    """Pull stale (repository:tag@sha256:...) on the host by digest and load them into minikube under their tag."""
    if not stale:
        return
    print(f"{len(stale)} image(s) changed digest under the same tag: {' '.join(stale)}")
    by_digest: dict[str, str] = {}
    for image in stale:
        tagged, _, digest = image.partition("@")
        by_digest[f"{tagged.rpartition(':')[0]}@{digest}"] = tagged
    references = list(by_digest)
    for start in range(0, len(references), BATCH_SIZE):
        pulled = _in_batches(references[start : start + BATCH_SIZE], "pulling", _pull)
        for reference in pulled:
            process.run(["docker", "tag", reference, by_digest[reference]])
        _import([by_digest[reference] for reference in pulled])


def load_images(references: list[str]) -> None:
    """Pull references on the host and load them into minikube, BATCH_SIZE at a time."""
    loaded = process.output(["minikube", "image", "ls", "-p", PROFILE]).splitlines()
    to_fetch = missing_images(references, loaded)
    if not to_fetch:
        print("All images already loaded - nothing to pull.")
        return
    print(f"{len(to_fetch)} image(s) need pulling + loading: {' '.join(to_fetch)}")
    for start in range(0, len(to_fetch), BATCH_SIZE):
        batch = to_fetch[start : start + BATCH_SIZE]
        to_pull = [image for image in batch if not is_cached(image)]
        if to_pull:
            # A docker pull of a cached image still asks the registry: 212 s for 60 images.
            print(f"Pulling batch: {' '.join(to_pull)}")
            _in_batches(to_pull, "pulling", _pull)
        _import(batch)
    still_missing = missing_images(references, process.output(["minikube", "image", "ls", "-p", PROFILE]).splitlines())
    if still_missing:
        print(f"WARNING: not in minikube after loading: {' '.join(still_missing)}", file=sys.stderr)


@lock.holding("provision-cluster")
def provision() -> None:
    """Run every provisioning step; each skips what is already done."""
    disk.check(disk.PROVISION)
    print("Running helm dependency update...")
    dependency.sync()
    images = _provisioned_images()
    start_node(functools.partial(load_images, images))
    # monitoring-logging's alloy DaemonSet hardcodes this AKS nodeSelector; values cannot clear it.
    kube.kubectl("label", "node", PROFILE, "kubernetes.azure.com/agentpool=userpool", "--overwrite")
    remove_old_images(images)
    _install_edge()
    print(
        "\nCluster provisioned. Next steps:",
        "  1. podiumd-minikube deploy (or podiumd-minikube deploy --full for every optional profile).",
        "  2. podiumd-minikube setup-tunnel for external reachability.",
        sep="\n",
    )


def _provisioned_images() -> list[str]:
    """Return the images of this chart's fully-enabled render, the edge (NGF, the WAF) and cert-manager."""
    print("Deriving the image list from the currently-selected podiumd version...")
    # The kubelet pulls one image at a time; loaded first, the edge and cert-manager wait for none.
    waf_render = serialize_yaml_all(waf.rendered([]))
    edge = f"{gateway.ngf_template()}\n---\n{pki.cert_manager_template()}\n---\n{waf_render}"
    gateway.build_geoip2_image()
    # By tag, as chart_images(): missing_images matches `minikube image ls`, which lists no digests.
    edge_images = [
        *manifests.images(manifests.strip_image_digests(edge)),
        gateway.geoip2_image(),
        edge_access.DOWNLOADER,
    ]
    images = sorted({*chart_images(), *edge_images})
    print(f"{len(images)} image(s) referenced by this chart's fully-enabled render, the edge and cert-manager.")
    return images


def _install_edge() -> None:
    """Return the Gateway API CRDs, NGINX Gateway Fabric and cert-manager (in parallel), then the cluster issuer."""
    gateway.install_crds()
    with ThreadPoolExecutor() as pool:
        installs = [pool.submit(gateway.install), pool.submit(pki.install_cert_manager)]
        for future in installs:
            future.result()
    pki.install_issuer()
