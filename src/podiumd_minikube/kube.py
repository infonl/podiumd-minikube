"""kubectl access to this project's minikube cluster."""

import base64
import json

from podiumd_minikube import polling
from podiumd_minikube import process
from podiumd_minikube.objects import Doc
from podiumd_minikube.paths import EDGE_NAMESPACE
from podiumd_minikube.paths import EDGE_SERVICE
from podiumd_minikube.paths import NAMESPACE
from podiumd_minikube.paths import PROFILE

# Waiting for a restarted pod; Postgres and Keycloak take up to a few minutes.
POD_TIMEOUT = 300
# ECK resources; ECK renders their StatefulSets and Deployments itself.
ECK_KINDS = ("Elasticsearch", "Kibana")


def kubectl(*args: str, stdin: str | None = None) -> str:
    """Stdout of kubectl args; raises ProcessError on failure."""
    return process.output(["kubectl", *args], stdin=stdin)


def kubectl_shown(*args: str, stdin: str | None = None) -> None:
    """Run kubectl args with its output on the terminal; raise ProcessError on failure."""
    process.run(["kubectl", *args], stdin=stdin, capture=False)


def apply(manifest: str, *args: str, shown: bool = False) -> None:
    """Apply manifest server-side, taking over fields other managers own; shown: kubectl's output on the terminal.

    Client-side apply of the edge's 50 objects took 15 s (it fetches the OpenAPI v2 spec), server-side 2 s.
    """
    (kubectl_shown if shown else kubectl)(
        "apply", "--server-side", "--force-conflicts", *args, "-f", "-", stdin=manifest
    )


def is_kubectl_ok(*args: str) -> bool:
    """Whether kubectl args succeeds; output is discarded."""
    return process.succeeds(["kubectl", *args])


def require_reachable() -> None:
    """Raise UserError when minikube's API server does not answer."""
    if not is_kubectl_ok("get", "--raw", "/readyz"):
        msg = "minikube's API server is unreachable: run `podiumd-minikube start-cluster`"
        raise process.UserError(msg)


def node(command: str) -> str:
    """Stdout of a shell command run on the minikube node; minikube ssh forwards no stdin."""
    return process.output(["minikube", "ssh", "-p", PROFILE, "--", command])


def crictl(*args: str) -> Doc:
    """Return the JSON output of crictl args on the minikube node."""
    return json.loads(node(" ".join(["sudo", "crictl", *args, "-o", "json"])))


def get_json(*args: str) -> Doc:
    """Return the parsed `kubectl get <args> -o json`."""
    return json.loads(kubectl("get", *args, "-o", "json"))


def secret_data(name: str, namespace: str = NAMESPACE) -> dict[str, str]:
    """Return Secret name's data, decoded."""
    data: dict[str, str] = get_json("secret", name, "-n", namespace).get("data") or {}
    return {key: base64.b64decode(value).decode() for key, value in data.items()}


def django_shell(app: str, script: str) -> None:
    """Run script in Deployment app's Django shell; it reaches the pod on stdin, so no secret is in argv."""
    shell = ["python", "src/manage.py", "shell"]
    kubectl_shown("exec", "-i", f"deploy/{app}", "-c", app, "-n", NAMESPACE, "--", *shell, stdin=script)


def reference(api_version: str, kind: str, name: str = "") -> str:
    """kubectl's "Kind.group/name" for an object, or "Kind.group" for all of a kind."""
    group = api_version.rpartition("/")[0]
    kinds = f"{kind}.{group}" if group else kind
    return f"{kinds}/{name}" if name else kinds


def is_present(resource: str, namespace: str = NAMESPACE) -> bool:
    """Whether resource ("deployment/x", "job/y") exists in namespace."""
    return is_kubectl_ok("get", resource, "-n", namespace)


def edge_ip() -> str:
    """Return the edge's LoadBalancer IP, or "" when minikube tunnel has not assigned one."""
    result = process.run(
        [
            "kubectl",
            "get",
            "svc",
            EDGE_SERVICE,
            "-n",
            EDGE_NAMESPACE,
            "-o",
            "jsonpath={.status.loadBalancer.ingress[0].ip}",
        ],
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def true_conditions(resource: Doc) -> set[str]:
    """Return the types of resource's status conditions that are True."""
    conditions: list[Doc] = resource.get("status", {}).get("conditions") or []
    return {str(condition["type"]) for condition in conditions if condition.get("status") == "True"}


def serving_pod(pods: list[Doc]) -> str:
    """Name of the first pod that is Ready and not terminating; "" when none is.

    Right after `rollout status` succeeds, the old pod is still listed while it
    terminates; exec into it fails once it is gone (the Keycloak sync timed out
    on it).
    """
    for pod in pods:
        if "Ready" in true_conditions(pod) and not pod["metadata"].get("deletionTimestamp"):
            return str(pod["metadata"]["name"])
    return ""


def first_pod(selector: str) -> str:
    """Name of a serving pod matching the label selector; UserError when none is Ready within POD_TIMEOUT.

    A deploy can restart the pod (a changed pod template) just before it is used.
    """
    name = polling.wait_until(
        lambda: serving_pod(get_json("pod", "-n", NAMESPACE, "-l", selector)["items"]), timeout=POD_TIMEOUT, interval=2
    )
    if not name:
        msg = f"no Ready pod with labels {selector} in namespace {NAMESPACE}: check `kubectl get pod -l {selector}`"
        raise process.UserError(msg)
    return name


def is_rolled_out(workload: Doc) -> bool:
    """Whether a workload runs its current spec and is ready.

    Elasticsearch and Kibana: ECK's own status (its StatefulSets are not rendered); a
    single node is yellow.
    """
    status = workload.get("status", {})
    current = status.get("observedGeneration", 0) >= workload["metadata"].get("generation", 0)
    if workload.get("kind") in ECK_KINDS:
        return current and status.get("health") in {"green", "yellow"} and status.get("phase", "Ready") == "Ready"
    wanted = workload.get("spec", {}).get("replicas", 1)
    updated = status.get("updatedReplicas", 0)
    # readyReplicas also counts old pods while a rollout replaces them.
    old_gone = status.get("replicas", 0) <= updated
    return current and updated >= wanted and old_gone and status.get("readyReplicas", 0) >= wanted
