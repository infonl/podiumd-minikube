"""Runs Redis and Keycloak with the chart's pod counts for the tests that need more than one pod.

values.yaml runs one pod of each. `on` renders the chart with the counts below
and applies only what differs from the plain render: changed fields as a merge
patch, objects only that render has (a PodDisruptionBudget the chart renders for
more than one pod). `off` does the reverse. `on` leaves ConfigMap MARKER, so a deploy runs `off` after a
missed one: its Helm upgrade resets the counts, not the patched fields or the created objects.
"""

import json

from typing import TYPE_CHECKING
from typing import cast

from podiumd_minikube import kube
from podiumd_minikube import lock
from podiumd_minikube import manifests
from podiumd_minikube import polling
from podiumd_minikube import process
from podiumd_minikube import services
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import serialize_yaml_all
from podiumd_minikube.paths import NAMESPACE

if TYPE_CHECKING:
    from podiumd_minikube.deploy import Options

# StatefulSet -> (the value that sets its pod count, the chart's default count).
MULTI_POD = {
    "redis-ha": ("podiumd.redis-operator.redis-ha.replicaCount", 3),
    "keycloak": ("podiumd.keycloak.instances", 2),
}
SETS = [arg for value, count in MULTI_POD.values() for arg in ("--set", f"{value}={count}")]
# Keycloak starts in about a minute; its realm sync waits for it.
READY_TIMEOUT = 300
# Without this chart's labels, so a deploy's prune leaves it alone.
MARKER = "podiumd-minikube-replicas-on"

Key = tuple[str, str, str]


def _key(doc: Doc) -> Key:
    return doc["apiVersion"], doc["kind"], manifests.name_of(doc)


def merge_patch(old: object, new: object) -> object:
    """Return the JSON merge patch (RFC 7386) that turns old into new; lists are replaced whole."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return new
    before = cast("Doc", old)
    after = cast("Doc", new)
    patch: Doc = {key: None for key in before if key not in after}
    for key, value in after.items():
        if key not in before:
            patch[key] = value
        elif before[key] != value:
            patch[key] = merge_patch(before[key], value)
    return patch


def changes(
    source: list[Doc],
    target: list[Doc],
) -> tuple[list[Doc], dict[Key, object], list[Key]]:
    """(objects to create, merge patches per object, objects to delete) that turn source into target."""
    before = {_key(doc): doc for doc in source}
    after = {_key(doc): doc for doc in target}
    created = [doc for key, doc in after.items() if key not in before]
    kept = {key: doc for key, doc in after.items() if key in before}
    changed = {key: doc for key, doc in kept.items() if before[key] != doc}
    patches = {key: merge_patch(before[key], doc) for key, doc in changed.items()}
    deleted = [key for key in before if key not in after]
    return created, patches, deleted


def _counted(counts: dict[str, int]) -> list[str] | None:
    """None while a StatefulSet in counts lacks its pod count or has not rolled out; else its names."""
    for name, count in counts.items():
        statefulset = kube.get_json(f"statefulset/{name}", "-n", NAMESPACE)
        if statefulset["spec"].get("replicas") != count or not kube.is_rolled_out(statefulset):
            return None
    return list(counts)


@lock.holding("replicas")
def _apply_changes(source: list[Doc], target: list[Doc]) -> None:
    """Create, patch and delete the live objects so that source becomes target."""
    created, patches, deleted = changes(source, target)
    if created:
        kube.kubectl_shown("apply", "-n", NAMESPACE, "-f", "-", stdin=serialize_yaml_all(created))
    for key, patch in patches.items():
        reference = kube.reference(*key)
        kube.kubectl_shown("patch", reference, "-n", NAMESPACE, "--type", "merge", "-p", json.dumps(patch))
    for key in deleted:
        kube.kubectl_shown("delete", kube.reference(*key), "-n", NAMESPACE, "--ignore-not-found")


def is_on() -> bool:
    """Whether `on` ran without a later `off`."""
    return kube.is_present(f"configmap/{MARKER}")


def switch(*, on: bool, selected: "Options") -> None:
    """Apply the chart's pod counts (on) or values.yaml's one pod (off) to selected's render, then wait for the pods."""
    print("Rendering with one pod and with the chart's pod counts...")
    one, several = selected.render().docs, selected.render(*SETS).docs
    if on:
        marker = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": MARKER}}
        kube.apply(serialize_yaml_all([marker]), "-n", NAMESPACE)
    _apply_changes(*((one, several) if on else (several, one)))
    counts = {name: count if on else 1 for name, (_, count) in MULTI_POD.items()}
    waits = ", ".join(f"{name} at {count}" for name, count in counts.items())
    print(f"Waiting for {waits}...")
    if polling.wait_until(lambda: _counted(counts), timeout=READY_TIMEOUT, interval=5) is None:
        msg = f"after {READY_TIMEOUT}s: not at their pod count: check `kubectl get statefulset -n {NAMESPACE}`"
        raise process.UserError(msg)
    if not on:
        # The operator promotes no replica: when the master was a removed pod, redis-ha-0 stays a read-only replica.
        kube.kubectl_shown(
            "exec", "-n", NAMESPACE, "redis-ha-0", "-c", "redis-ha", "--", "redis-cli", "REPLICAOF", "NO", "ONE"
        )
    # The operator then records the master in the RedisReplication's status, and the label CronJob labels it.
    kube.first_pod(services.REDIS_MASTER)
    if not on:
        kube.kubectl("delete", "configmap", MARKER, "-n", NAMESPACE, "--ignore-not-found")
    print("Done.")
