"""Who may reach the edge, as ExternalsPodiumD's acceptance (accp-dimp) and podiumd-infra (PR #264, 5e7c59c).

An EER geoblock on every host and an IP allowlist on the admin paths, as NGF snippets. Every client of minikube has an
RFC 1918 address (the laptop through minikube's Docker network, apps through the pod network), which both rules let
through; a pod that sends another address in X-Forwarded-For exercises the deny path.

The geoblock reads the DB-IP Lite country database (CC BY 4.0, "IP Geolocation by DB-IP", https://db-ip.com), which a
Job downloads into PersistentVolumeClaim CLAIM; NGF's data plane mounts it read-only and fails to load without it.
"""

from podiumd_minikube import kube
from podiumd_minikube import process
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import serialize_yaml_all
from podiumd_minikube.paths import EDGE_NAMESPACE

CLAIM = "ngf-geoblock"
MOUNT = "/etc/nginx/geoip2"
DATABASE = "dbip-country-lite.mmdb"
ALLOWLIST = "keycloak-admin-allowlist"
# accp-dimp's SnippetsPolicy that loaded the module; deleted before the data plane's image loads it.
MODULE_LOADER = "ngf-geoblock-module-loader"
# podiumd-infra's copy of accp-dimp's SnippetsFilter keycloak-admin-allowlist (2026-12-02), source by source.
ADMIN_SOURCES: dict[str, list[str]] = {
    "Gem": ["2a02:a443:11b3:0:9412:9233:80e:9bcc/128"],
    "ADO agent": ["20.61.187.67/32", "51.145.225.10/32"],
    "SSC": ["45.130.216.186/32"],
    "PROD FW fw-prod-conn": ["20.123.145.206/32"],
    "ACCP FW fw-accp-conn": ["51.136.94.77/32"],
    "Dimpact Productbeheer": ["217.119.234.74/32", "217.119.234.94/32", "217.119.234.130/32"],
    "Maykin": ["31.223.172.253/32", "81.171.12.59/32"],
    "ICATT": ["84.38.231.246/32"],
    "INFO": ["80.79.194.23/32", "80.79.194.3/32", "185.61.53.184/32", "2a02:1d8:0:103b::1002/128"],
}
# Kees: nothing from the laptop is blocked; where podiumd-infra adds infra.yaml access.adminAllow.
RFC1918 = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
# The backends whose /admin the allowlist guards: podiumd-infra's (omc, keycloak-service) and every Django app's
# (helm-charts #836, migrate-gateway-admin-allowlist.py DJANGO_SERVICES), without "-nginx": the estates route to an
# app's nginx Service, the chart's Ingresses of objecten, opennotificaties and referentielijsten to the app itself.
# WHOLE_SERVICES: guarded whole, as an "-admin" host of keycloak-service.
ADMIN_PATH_SERVICES = frozenset((
    "omc", "keycloak-service", "objecten", "objecttypen", "openarchiefbeheer", "openbeheer", "openformulieren",
    "openinwoner", "openklant", "opennotificaties", "openvtb", "openzaak", "referentielijsten",
))  # fmt: skip
WHOLE_SERVICES = frozenset(("monitoring-logging-grafana",))
EER = (
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR",
    "DE", "GR", "HU", "IS", "IE", "IT", "LV", "LI", "LT", "LU",
    "MT", "NL", "NO", "PL", "PT", "RO", "SK", "SI", "ES", "SE",
)  # fmt: skip
# accp-dimp's internal ranges, RFC 1918 among them. Not podiumd-infra's GitHub runner ranges: no runner calls minikube.
INTERNAL = (
    "10.0.0.0/8", "127.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "168.63.129.16/32", "::1/128", "fc00::/7",
    "fe80::/10",
)  # fmt: skip
# nginx's block opener; a literal brace in an f-string needs doubling, which flake8 reads as a comment.
BLOCK_OPEN = "{"


def _block(lines: list[str]) -> list[str]:
    return [f"    {line}" for line in lines]


def _geoblock() -> str:
    """Return accp-dimp's ngf-geoblock-eer http context, on DB-IP."""
    return "\n".join([
        "# IP Geolocation by DB-IP (https://db-ip.com), CC BY 4.0.",
        f"geoip2 {MOUNT}/{DATABASE} {BLOCK_OPEN}",
        "    auto_reload 1h;",
        "    $ngf_geoblock_country default=ZZ source=$remote_addr country iso_code;",
        "}",
        "map $ngf_geoblock_country $ngf_geoblock_eer_allowed {",
        *_block(["default 0;", *(f"{country} 1;" for country in EER)]),
        "}",
        "geo $ngf_geoblock_internal_allowed {",
        *_block(["default 0;", *(f"{cidr} 1;" for cidr in INTERNAL)]),
        "}",
        "map $uri $ngf_geoblock_acme_http01_allowed {",
        *_block(["default 0;", r"~^/\.well-known/acme-challenge/ 1;"]),
        "}",
        'map "$host:$uri" $ngf_geoblock_url_allowed {',
        *_block(["default 0;"]),
        "}",
        ('map "$ngf_geoblock_url_allowed:$ngf_geoblock_internal_allowed:$ngf_geoblock_eer_allowed"'
         " $ngf_geoblock_block_raw {"),
        *_block(["default 1;", "~^1: 0;", '"0:1:0" 0;', '"0:1:1" 0;', '"0:0:1" 0;']),
        "}",
        'map "$ngf_geoblock_acme_http01_allowed:$ngf_geoblock_block_raw" $ngf_geoblock_block {',
        *_block(["default 1;", '"1:0" 0;', '"1:1" 0;', '"0:0" 0;', '"0:1" 1;']),
        "}",
        "",
    ])  # fmt: skip


def _allowlist_lines() -> str:
    sources = {**ADMIN_SOURCES, "minikube: the laptop and the pod network": list(RFC1918)}
    lines = [
        line
        for source, cidrs in sources.items()
        for line in (f"# {source} source IPs:", *(f"allow {cidr};" for cidr in cidrs))
    ]
    return "\n".join([*lines, "deny all;", ""])


def snippets(kind: str, name: str, spec: Doc, labels: dict[str, str]) -> Doc:
    """Return an NGF SnippetsPolicy or SnippetsFilter in the edge's namespace."""
    metadata = {"name": name, "namespace": EDGE_NAMESPACE, "labels": labels}
    return {"apiVersion": "gateway.nginx.org/v1alpha1", "kind": kind, "metadata": metadata, "spec": spec}


def manifests(target: Doc, labels: dict[str, str]) -> list[Doc]:
    """Return the geoblock (on target, a Gateway reference) and the admin allowlist.

    The data plane's image loads ngx_http_geoip2_module itself (podiumd-infra 5e7c59c), not SnippetsPolicy
    MODULE_LOADER: NGF's init container drops the SnippetsPolicy includes on a container restart in place.
    """

    geoblock = [
        {"context": "http", "value": _geoblock()},
        {"context": "http.server", "value": "if ($ngf_geoblock_block) {\n    return 403;\n}\n"},
    ]
    allowlist = [{"context": "http.server.location", "value": _allowlist_lines()}]
    return [
        snippets("SnippetsPolicy", "ngf-geoblock-eer", {"targetRefs": [target], "snippets": geoblock}, labels),
        snippets("SnippetsFilter", ALLOWLIST, {"snippets": allowlist}, labels),
    ]


def guard(service: str, host: str) -> str:
    """How the allowlist guards a route of host to service: "all", "admin" (/admin only) or ""."""
    if service in WHOLE_SERVICES or (
        service == "keycloak-service" and host.split(".", maxsplit=1)[0].endswith("-admin")
    ):
        return "all"
    return "admin" if service.removesuffix("-nginx") in ADMIN_PATH_SERVICES else ""


def extension(name: str = ALLOWLIST) -> Doc:
    """Return the route filter that applies SnippetsFilter name (default: the allowlist)."""
    return {
        "type": "ExtensionRef",
        "extensionRef": {"group": "gateway.nginx.org", "kind": "SnippetsFilter", "name": name},
    }


# podiumd-infra's, without its digest: provision-cluster loads images by tag, and the kubelet does not match a
# digest reference to a loaded image (manifests.strip_image_digests).
DOWNLOADER = "docker.io/curlimages/curl:8.17.0"
DOWNLOAD_JOB = "ngf-geoblock-database"
DOWNLOAD_TIMEOUT = "300s"
# DB-IP publishes a month's file on its first day; until then the previous month's is the newest.
DOWNLOAD_SCRIPT = f"""set -eu
cd {MOUNT}
for month in "$(date -u +%Y-%m)" "$(date -u -d "@$(( $(date -u +%s) - 86400 * $(date -u +%e) ))" +%Y-%m)"; do
  if curl -fsSL --retry 3 -o new.mmdb.gz "https://download.db-ip.com/free/dbip-country-lite-$month.mmdb.gz"; then
    gunzip -f new.mmdb.gz && mv -f new.mmdb {DATABASE} && echo "DB-IP Lite Country $month in {CLAIM}" && exit 0
  fi
done
if [ -s {DATABASE} ]; then echo "DB-IP download failed: {CLAIM} keeps its {DATABASE}"; exit 0; fi
echo "DB-IP download failed and {CLAIM} has no {DATABASE}: the geoblock cannot load" >&2
exit 1
"""


def claim() -> Doc:
    """Return the volume of the country database; minikube's one node needs no ReadWriteMany."""
    return {
        "apiVersion": "v1",
        "kind": "PersistentVolumeClaim",
        "metadata": {"name": CLAIM, "namespace": EDGE_NAMESPACE},
        "spec": {"accessModes": ["ReadWriteOnce"], "resources": {"requests": {"storage": "1Gi"}}},
    }


def download_job() -> Doc:
    """Return the Job that puts the newest DB-IP Lite Country database on the claim."""
    container = {
        "name": "download",
        "image": DOWNLOADER,
        "command": ["sh", "-c", DOWNLOAD_SCRIPT],
        "volumeMounts": [{"name": "database", "mountPath": MOUNT}],
        "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"memory": "128Mi"}},
    }
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": DOWNLOAD_JOB, "namespace": EDGE_NAMESPACE},
        "spec": {
            "backoffLimit": 2,
            "ttlSecondsAfterFinished": 86400,
            "template": {
                "spec": {
                    "restartPolicy": "Never",
                    # The image's USER is a name (curl_user), which the kubelet cannot check against runAsNonRoot.
                    "securityContext": {
                        "runAsNonRoot": True,
                        "runAsUser": 100,
                        "runAsGroup": 101,
                        "seccompProfile": {"type": "RuntimeDefault"},
                    },
                    "containers": [container],
                    "volumes": [{"name": "database", "persistentVolumeClaim": {"claimName": CLAIM}}],
                }
            },
        },
    }


def nginx_values() -> Doc:
    """Return the NGF chart values under nginx that mount the database into the data plane."""
    return {
        "pod": {"volumes": [{"name": CLAIM, "persistentVolumeClaim": {"claimName": CLAIM, "readOnly": True}}]},
        "container": {"volumeMounts": [{"name": CLAIM, "mountPath": MOUNT, "readOnly": True}]},
    }


def refresh_database() -> None:
    """Put the newest country database on claim CLAIM (made when missing); UserError when the claim has none."""
    print("Downloading the DB-IP Lite Country database for the geoblock...")
    kube.apply(serialize_yaml_all([claim()]))
    kube.kubectl("delete", "job", DOWNLOAD_JOB, "-n", EDGE_NAMESPACE, "--ignore-not-found", "--wait")
    kube.apply(serialize_yaml_all([download_job()]))
    job = f"job/{DOWNLOAD_JOB}"
    done = process.run(
        ["kubectl", "wait", "--for=condition=complete", job, "-n", EDGE_NAMESPACE, f"--timeout={DOWNLOAD_TIMEOUT}"],
        check=False,
    )
    logs = process.run(["kubectl", "logs", job, "-n", EDGE_NAMESPACE], check=False)
    said = (logs.stdout or logs.stderr or "").strip()
    if done.returncode != 0:
        msg = f"Job {EDGE_NAMESPACE}/{DOWNLOAD_JOB} did not complete within {DOWNLOAD_TIMEOUT}: {said}"
        raise process.UserError(msg)
    print(f"  {said}")
