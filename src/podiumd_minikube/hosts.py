"""The *.local hostnames this chart's Ingresses can have."""

from podiumd_minikube import chart
from podiumd_minikube import manifests
from podiumd_minikube import releases
from podiumd_minikube.objects import Doc

MARKER = "# podiumd-minikube"


def chart_hosts() -> list[str]:
    """Ingress hosts of a render with every profile on (for /etc/hosts and the TLS certificate).

    No fixup changes a host, so only the Ingresses are parsed.
    """
    return ingress_hosts(manifests.of_kind(releases.umbrella_template(*chart.everything_args()), "Ingress"))


def hosts_line(ip: str, hostnames: list[str]) -> str:
    """Return the /etc/hosts line mapping hostnames to ip, with this project's marker."""
    return f"{ip} {' '.join(hostnames)}  {MARKER}"


def _backends(rule: Doc) -> set[str]:
    paths: list[Doc] = manifests.section(rule, "http").get("paths") or []
    return {str(manifests.section(manifests.section(path, "backend"), "service").get("name")) for path in paths}


def ingress_hosts(docs: list[Doc], service: str | None = None) -> list[str]:
    """Sorted unique hosts of the Ingresses in docs; with service, only those of rules with that backend."""
    rules = [rule for rule in manifests.ingress_rules(docs) if rule.get("host")]
    if service is not None:
        rules = [rule for rule in rules if service in _backends(rule)]
    return sorted({str(rule["host"]) for rule in rules})
