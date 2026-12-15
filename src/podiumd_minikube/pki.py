"""The local CA that signs this cluster's TLS certificates, and the cert-manager issuer for it.

The reference environments use Let's Encrypt; minikube has no public DNS, so
a CA created once per checkout in .pki/ (gitignored) takes its place. Clients
outside the cluster (browsers, podiumd-tests) trust .pki/ca.crt.
"""

import base64
import json
import tempfile

from pathlib import Path

import certifi

from podiumd_minikube import kube
from podiumd_minikube import memory
from podiumd_minikube import polling
from podiumd_minikube import process
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import serialize_yaml
from podiumd_minikube.objects import serialize_yaml_all
from podiumd_minikube.paths import CHART_DIR
from podiumd_minikube.paths import EDGE_NAMESPACE
from podiumd_minikube.paths import RELEASE_NAME

PKI_DIR = CHART_DIR / ".pki"
CA_CERT = PKI_DIR / "ca.crt"
CA_KEY = PKI_DIR / "ca.key"
CA_DAYS = 3650

# As ExternalsPodiumD; OLD_CERT_MANAGER_NAMESPACE is where clusters provisioned before 2026-10-13 have it.
CERT_MANAGER_NAMESPACE = EDGE_NAMESPACE
OLD_CERT_MANAGER_NAMESPACE = "cert-manager"
# As ExternalsPodiumD (pipelines/includes/haven/cert-manager.yml): this chart, with the images it pins.
CERT_MANAGER_VERSION = "v1.20.3"
CERT_MANAGER_IMAGE_TAG = "v1.19.3"
CERT_MANAGER_CHART_ARGS = ["cert-manager", "jetstack/cert-manager", "--version", CERT_MANAGER_VERSION]
ISSUER = "podiumd-local-ca"


def ensure_ca() -> bool:  # noqa: FNE005 - creates the CA
    """Create .pki/ca.key and .pki/ca.crt unless both exist; True when created."""
    if CA_CERT.is_file() and CA_KEY.is_file():
        return False
    PKI_DIR.mkdir(mode=0o700, exist_ok=True)
    process.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:4096", "-nodes", "-sha256",
         "-days", str(CA_DAYS), "-subj", "/CN=podiumd-minikube local CA",
         "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign",
         "-keyout", str(CA_KEY), "-out", str(CA_CERT)],
    )  # fmt: skip
    CA_KEY.chmod(0o600)
    return True


def cert_manager_values() -> Doc:
    """ExternalsPodiumD's pipelines/values/cert-manager.yml without its AKS parts (ACR images, nodeSelector)."""
    # The cainjector caches every Secret and CRD it watches: 98 MiB at the Go default GOGC 100.
    go_env = {"GOGC": "50", **memory.GO_NO_HUGE_PAGES}

    def component(request: str, limit: str) -> Doc:
        return {
            "image": {"tag": CERT_MANAGER_IMAGE_TAG},
            "replicaCount": 1,
            "resources": {"requests": {"cpu": "10m", "memory": request}, "limits": {"cpu": "20m", "memory": limit}},
            "extraEnv": [{"name": name, "value": value} for name, value in go_env.items()],
        }

    return {
        "crds": {"enabled": True},
        **component("48Mi", "128Mi"),
        "config": {
            "apiVersion": "controller.config.cert-manager.io/v1alpha1",
            "kind": "ControllerConfiguration",
            "enableGatewayAPI": True,
        },
        "webhook": component("32Mi", "64Mi"),
        "cainjector": component("96Mi", "256Mi"),
        "acmesolver": {"image": {"tag": CERT_MANAGER_IMAGE_TAG}},
        "startupapicheck": {"enabled": False},
    }


def _move_from_old_namespace() -> None:
    """Uninstalls a cert-manager release in OLD_CERT_MANAGER_NAMESPACE, keeping its CRDs and so every Certificate.

    The CRDs get the new release's ownership, else helm refuses to adopt them.
    """
    if not process.output(["helm", "list", "-n", OLD_CERT_MANAGER_NAMESPACE, "-q", "-f", "^cert-manager$"]).strip():
        return
    print(f"Moving cert-manager from namespace {OLD_CERT_MANAGER_NAMESPACE!r} to {CERT_MANAGER_NAMESPACE!r}...")
    kube.kubectl(
        "annotate", "crd", "-l", "app.kubernetes.io/instance=cert-manager", "--overwrite",
        "helm.sh/resource-policy=keep", f"meta.helm.sh/release-namespace={CERT_MANAGER_NAMESPACE}",
    )  # fmt: skip
    process.run(["helm", "uninstall", "cert-manager", "-n", OLD_CERT_MANAGER_NAMESPACE, "--wait"], capture=False)
    kube.kubectl("delete", "namespace", OLD_CERT_MANAGER_NAMESPACE, "--wait=true")


def _is_installed() -> bool:
    """Return True when the cert-manager release runs CERT_MANAGER_VERSION with cert_manager_values()."""
    releases = json.loads(process.output(["helm", "list", "-n", CERT_MANAGER_NAMESPACE, "-o", "json"]))
    if not any(release["chart"] == f"cert-manager-{CERT_MANAGER_VERSION}" for release in releases):
        return False
    values = process.output(["helm", "get", "values", "cert-manager", "-n", CERT_MANAGER_NAMESPACE, "-o", "json"])
    return json.loads(values) == cert_manager_values()


def _add_jetstack_repo() -> None:
    process.run(["helm", "repo", "add", "jetstack", "https://charts.jetstack.io"], check=False)
    process.fetch(["helm", "repo", "update", "jetstack"])


def cert_manager_template() -> str:
    """Return the cert-manager chart rendered as install_cert_manager installs it."""
    _add_jetstack_repo()
    return process.fetch(
        ["helm", "template", *CERT_MANAGER_CHART_ARGS, "-f", "-"], stdin=serialize_yaml(cert_manager_values())
    )


def install_cert_manager() -> None:
    """Installs or upgrades cert-manager to CERT_MANAGER_VERSION and its values; skips it when both run."""
    _move_from_old_namespace()
    if _is_installed():
        print(f"cert-manager {CERT_MANAGER_VERSION} already installed in {CERT_MANAGER_NAMESPACE!r} - skipping.")
        return
    print(f"Installing cert-manager {CERT_MANAGER_VERSION}...")
    _add_jetstack_repo()
    process.fetch(
        ["helm", "upgrade", "--install", *CERT_MANAGER_CHART_ARGS,
         "-n", CERT_MANAGER_NAMESPACE, "--create-namespace", "--reset-values", "--rollback-on-failure",
         "--server-side=false", "--wait", "--timeout=10m", "-f", "-"],
        stdin=serialize_yaml(cert_manager_values()),
        shown=True,
    )  # fmt: skip


def issuer_manifests() -> str:
    """Return the CA Secret (from .pki/), the ClusterIssuer that signs with it and the webhook restart."""
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "kubernetes.io/tls",
        "metadata": {"name": ISSUER, "namespace": CERT_MANAGER_NAMESPACE},
        "stringData": {
            "tls.crt": CA_CERT.read_text(encoding="utf-8"),
            "tls.key": CA_KEY.read_text(encoding="utf-8"),
        },
    }
    issuer = {
        "apiVersion": "cert-manager.io/v1",
        "kind": "ClusterIssuer",
        "metadata": {"name": ISSUER},
        "spec": {"ca": {"secretName": ISSUER}},
    }
    return serialize_yaml_all([secret, issuer, *webhook_restart_manifests()])


# The webhook renews its 7-day serving certificate on a timer that a suspended laptop holds back, so after a week
# of suspends the certificate expires (seen 2026-12-15). A restart issues a fresh one; with one replica the
# rolling update starts the new pod before it stops the old (maxSurge 1, maxUnavailable 0), so no gap. Twice a
# week leaves at least 3 days; a run missed during a suspend runs at the resume.
WEBHOOK_RESTART = "cert-manager-webhook-restart"
WEBHOOK_RESTART_SCHEDULE = "0 8 * * 1,4"
KUBECTL_IMAGE = "registry.k8s.io/kubectl:v1.37.0"


def webhook_restart_manifests() -> list[Doc]:
    """Return the CronJob that restarts cert-manager's webhook, with its ServiceAccount and RBAC."""
    metadata = {"name": WEBHOOK_RESTART, "namespace": CERT_MANAGER_NAMESPACE}
    deployment = "cert-manager-webhook"
    container = {
        "name": "restart",
        "image": KUBECTL_IMAGE,
        "args": ["rollout", "restart", f"deployment/{deployment}", "-n", CERT_MANAGER_NAMESPACE],
        "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": {"memory": "64Mi"}},
        "securityContext": {"runAsNonRoot": True, "runAsUser": 65532, "allowPrivilegeEscalation": False},
    }
    pod = {"serviceAccountName": WEBHOOK_RESTART, "restartPolicy": "OnFailure", "containers": [container]}
    job = {"backoffLimit": 3, "ttlSecondsAfterFinished": 86400, "template": {"spec": pod}}
    rbac = "rbac.authorization.k8s.io/v1"
    return [
        {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": metadata},
        {
            "apiVersion": rbac,
            "kind": "Role",
            "metadata": metadata,
            "rules": [
                {
                    "apiGroups": ["apps"],
                    "resources": ["deployments"],
                    "resourceNames": [deployment],
                    "verbs": ["get", "patch"],
                },
            ],
        },
        {
            "apiVersion": rbac,
            "kind": "RoleBinding",
            "metadata": metadata,
            "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": WEBHOOK_RESTART},
            "subjects": [{"kind": "ServiceAccount", "name": WEBHOOK_RESTART, "namespace": CERT_MANAGER_NAMESPACE}],
        },
        {
            "apiVersion": "batch/v1",
            "kind": "CronJob",
            "metadata": metadata,
            "spec": {
                "schedule": WEBHOOK_RESTART_SCHEDULE,
                "concurrencyPolicy": "Forbid",
                "successfulJobsHistoryLimit": 1,
                "failedJobsHistoryLimit": 1,
                "jobTemplate": {"spec": job},
            },
        },
    ]


def install_issuer() -> None:
    """Apply issuer_manifests; idempotent.

    Retried: after cert-manager's pods are replaced, its webhook has no CA until
    the new cainjector takes over the old leader lease (75 s after a move).
    """
    if ensure_ca():
        print(f"Created the local CA in {PKI_DIR} (trust {CA_CERT} in browsers and test clients).")
    manifests = issuer_manifests()

    def is_applied() -> bool:
        return process.run(["kubectl", "apply", "-f", "-"], stdin=manifests, check=False).returncode == 0

    if not polling.wait_until(is_applied, timeout=180, interval=5):
        kube.kubectl_shown("apply", "-f", "-", stdin=manifests)
    kube.kubectl_shown("wait", "--for=condition=Ready", f"clusterissuer/{ISSUER}", "--timeout=120s")


# The CA as pods use it: ConfigMap TRUST_CONFIGMAP mounted at TRUST_DIR in every container.
TRUST_CONFIGMAP = "podiumd-ca"
TRUST_DIR = "/etc/podiumd-ca"
TRUSTSTORE_PASSWORD = "changeit"  # nosec B105  # noqa: S105 - Java's default truststore password
TRUST_ENV = {
    # OpenSSL (Python ssl, httpx, .NET on Linux) and requests: public CAs plus ours.
    "SSL_CERT_FILE": f"{TRUST_DIR}/ca-bundle.pem",
    "REQUESTS_CA_BUNDLE": f"{TRUST_DIR}/ca-bundle.pem",
    "NODE_EXTRA_CA_CERTS": f"{TRUST_DIR}/ca.crt",
    "JAVA_TOOL_OPTIONS": (
        f"-Djavax.net.ssl.trustStore={TRUST_DIR}/truststore.p12 -Djavax.net.ssl.trustStoreType=PKCS12 "
        f"-Djavax.net.ssl.trustStorePassword={TRUSTSTORE_PASSWORD}"
    ),
}


def trust_configmap(namespace: str) -> str:
    """ConfigMap TRUST_CONFIGMAP: ca.crt, ca-bundle.pem (certifi's public CAs plus ours) and a Java truststore."""
    bundle = Path(certifi.where()).read_text(encoding="utf-8") + CA_CERT.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as directory:
        bundle_file, truststore = Path(directory) / "bundle.pem", Path(directory) / "truststore.p12"
        bundle_file.write_text(bundle, encoding="utf-8")
        # -jdktrust marks the certificates as trusted for Java (OpenSSL >= 3.2).
        process.run(
            ["openssl", "pkcs12", "-export", "-nokeys", "-jdktrust", "anyExtendedKeyUsage",
             "-in", str(bundle_file), "-out", str(truststore), "-passout", f"pass:{TRUSTSTORE_PASSWORD}"],
        )  # fmt: skip
        p12 = base64.b64encode(truststore.read_bytes()).decode()
    configmap = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": TRUST_CONFIGMAP,
            "namespace": namespace,
            "labels": {"app.kubernetes.io/instance": RELEASE_NAME},
        },
        "data": {"ca.crt": CA_CERT.read_text(encoding="utf-8"), "ca-bundle.pem": bundle},
        "binaryData": {"truststore.p12": p12},
    }
    return serialize_yaml(configmap, sort_keys=False)


def apply_trust(namespace: str) -> None:
    """Apply TRUST_CONFIGMAP (server-side: it exceeds client-side apply's annotation limit)."""
    kube.kubectl_shown(
        "apply", "--server-side", "--force-conflicts", "-n", namespace, "-f", "-", stdin=trust_configmap(namespace)
    )
