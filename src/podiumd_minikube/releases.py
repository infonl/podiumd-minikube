"""The Helm releases a deploy installs, named and placed as ExternalsPodiumD's pipelines do.

ExternalsPodiumD: release podiumd in namespace podiumd (pipelines/application.yml) and
monitoring-logging in namespace monitoring (pipelines/monitoring.yml). This chart's own
templates (Postgres, Mailpit, the mocks: what the estates get from Azure) are a third
release next to podiumd, which reaches them by short name.
"""

import hashlib
import json
import tempfile

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

from podiumd_minikube import chart
from podiumd_minikube import manifests
from podiumd_minikube import process
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import parse_yaml
from podiumd_minikube.objects import serialize_yaml
from podiumd_minikube.objects import serialize_yaml_all
from podiumd_minikube.paths import CHART_DIR
from podiumd_minikube.paths import MONITORING_NAMESPACE
from podiumd_minikube.paths import MONITORING_RELEASE
from podiumd_minikube.paths import NAMESPACE
from podiumd_minikube.paths import PODIUMD_RELEASE
from podiumd_minikube.paths import RELEASE_NAME
from podiumd_minikube.paths import VALUES_YAML
from podiumd_minikube.timing import timed

PODIUMD = PODIUMD_RELEASE
MONITORING = MONITORING_RELEASE
HELM_PLUGINS = CHART_DIR / "helm-plugins"
POST_RENDERER = "podiumd-minikube"
# ExternalsPodiumD's podiumd upgrade; monitoring-logging's adds --wait and its own timeout. --skip-crds:
# deploy.apply_crds applies the crds/ CRDs first (the Keycloak operator's from upstream, as the chart's
# install-keycloak-operator-crds.sh); Helm 4's install applied the subchart's older ones over them.
UPGRADE_ARGS = ["--timeout", "15m", "--server-side=true", "--force-conflicts", "--reset-values", "--skip-crds"]
# --skip-crds: crds.apply_monitoring_logging_crds applies the CRDs it needs, without the 12 unused ones
# (crds.UNUSED_MONITORING_LOGGING_CRDS: kube-apiserver memory); Helm would install them all.
MONITORING_ARGS = ["--timeout", "10m", "--wait", "--reset-values", "--skip-crds"]
# Deviation from ExternalsPodiumD (Helm's default 10): kube-apiserver keeps every revision's Secret decoded,
# about 17 MB of heap per upgrade of the three releases. 2 still allows one rollback.
HISTORY_ARGS = ["--history-max", "2"]


@dataclass
class Release:
    """One `helm upgrade --install`: what, where, and its own values and --set arguments."""

    name: str
    namespace: str
    chart: Path
    values: Doc
    sets: list[str] = field(default_factory=list[str])


SET_FLAGS = ("--set", "--set-string", "--set-file")
# OpenBao's static seal key (openbao.seal_key_args) belongs to podiumd's release only: Helm stores --set values.
_PODIUMD_ONLY = "podiumd.openbao.seal."


def _pairs(helm_args: list[str]) -> list[tuple[str, str]]:
    """helm_args as (flag, key=value) pairs; UserError on anything else, which cannot be routed to a release."""
    pairs = list(zip(helm_args[::2], helm_args[1::2], strict=False))
    routable = all(flag in SET_FLAGS and "=" in value for flag, value in pairs)
    if len(helm_args) % 2 or not routable:
        msg = f"deploy passes only {'/'.join(SET_FLAGS)} <key>=<value> pairs to helm, got: {' '.join(helm_args)}"
        raise process.UserError(msg)
    return pairs


def _split(helm_args: list[str], prefix: str) -> list[str]:
    """Return the --set pairs of helm_args under prefix, with the prefix removed."""
    pairs = [(flag, value.removeprefix(prefix)) for flag, value in _prefixed(helm_args, prefix)]
    return [arg for pair in pairs for arg in pair]


def _prefixed(helm_args: list[str], prefix: str) -> list[tuple[str, str]]:
    """Return the (flag, key=value) pairs of helm_args whose key=value starts with prefix."""
    return [(flag, value) for flag, value in _pairs(helm_args) if value.startswith(prefix)]


def _is_enabled(helm_args: list[str], key: str, *, default: bool) -> bool:
    """Return the last `--set key=true|false` in helm_args, else default."""
    values = [value for _, value in _pairs(helm_args) if value.startswith(f"{key}=")]
    found = [value.split("=", 1)[1] == "true" for value in values]
    return found[-1] if found else default


def releases(helm_args: list[str]) -> list[Release]:
    """Return this chart's release, podiumd, and monitoring-logging with the metrics profile; install order."""
    values = parse_yaml(VALUES_YAML.read_text(encoding="utf-8")) or {}
    podiumd_tgz = chart.tarball(PODIUMD)
    if podiumd_tgz is None:
        msg = "podiumd is not fetched: run podiumd-minikube set-podiumd-version"
        raise process.UserError(msg)
    own_sets = [
        arg for flag, value in _pairs(helm_args) if not value.startswith(_PODIUMD_ONLY) for arg in (flag, value)
    ]
    defaults = chart.podiumd_defaults()
    podiumd = podiumd_values()
    # Our templates read podiumd's values; Helm hands a subchart's defaults to the parent only
    # while the subchart is part of the release.
    own = Release(
        RELEASE_NAME,
        NAMESPACE,
        CHART_DIR,
        {PODIUMD: chart.merged(defaults, podiumd)},
        [*own_sets, "--set", f"{PODIUMD}.enabled=false", "--set", "metrics.enabled=false"],
    )
    found = [own, Release(PODIUMD, NAMESPACE, podiumd_tgz, podiumd, _split(helm_args, f"{PODIUMD}."))]
    if _is_enabled(helm_args, "metrics.enabled", default=values["metrics"]["enabled"]):
        monitoring_tgz = chart.tarball(MONITORING)
        if monitoring_tgz is None:
            msg = "monitoring-logging is not fetched: run podiumd-minikube set-podiumd-version"
            raise process.UserError(msg)
        sets = _split(helm_args, f"{MONITORING}.")
        found.append(Release(MONITORING, MONITORING_NAMESPACE, monitoring_tgz, values[MONITORING], sets))
    return found


def podiumd_values() -> Doc:
    """Return values.yaml's podiumd section fitted to podiumd's values (chart.with_podiumd_env, *_frankgateway)."""
    values = parse_yaml(VALUES_YAML.read_text(encoding="utf-8")) or {}
    defaults = chart.podiumd_defaults()
    return chart.with_podiumd_frankgateway(chart.with_podiumd_env(values[PODIUMD], defaults), defaults)


def umbrella_template(*args: str) -> str:
    """Raw `helm template` of this chart with args, podiumd's values as podiumd's release gets them."""
    with values_file({PODIUMD: podiumd_values()}) as values:
        return manifests.helm_template(*args, "--values", values)


def post_renderer_args(*, objecten_merged: bool, hold_zac: bool = False) -> list[str]:
    """--post-renderer and its arguments (cli.post_render's options)."""
    flags = ["--ca-trust", *(["--objecten-merged"] if objecten_merged else []), *(["--hold-zac"] if hold_zac else [])]
    return ["--post-renderer", POST_RENDERER, *(arg for flag in flags for arg in ("--post-renderer-args", flag))]


@contextmanager
def values_file(values: Doc) -> Generator[str]:
    """values in a temporary file, for helm's --values."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", encoding="utf-8") as file:
        file.write(serialize_yaml(values))
        file.flush()
        yield file.name


def helm(*args: str) -> list[str]:
    """argv of helm with this repository's plugins (the post-renderer) instead of the user's."""
    return ["env", f"HELM_PLUGINS={HELM_PLUGINS}", "helm", *args]


def digest(render: manifests.Render, post_render: list[str]) -> str:
    """sha256 of what an upgrade installs: the fixed-up render (chart, values, --set, fixups) and post-renderer flags.

    As podiumd-infra's helmSkipUnchanged, minus its inputs: the render covers them, and is deterministic with lookups.
    """
    sha = hashlib.sha256(json.dumps(post_render).encode())
    manifest = serialize_yaml_all([*render.docs, *render.large_configmaps, *render.crds])
    sha.update(manifest.encode())
    return sha.hexdigest()


def deployed_revision(release: Release) -> str:
    """Return release's deployed revision, "" when none; from its release Secret's labels (helm status decodes it)."""
    selector = f"owner=helm,name={release.name},status=deployed"
    labels = ["kubectl", "get", "secret", "-n", release.namespace, "-l", selector]
    return process.output([*labels, "-o", "jsonpath={.items[*].metadata.labels.version}"]).strip()


def upgrade(release: Release, post_render: list[str]) -> None:
    """`helm upgrade --install` of release, output shown."""
    flags = MONITORING_ARGS if release.name == MONITORING else UPGRADE_ARGS
    with values_file(release.values) as values:
        args = ["upgrade", "--install", release.name, str(release.chart), "--namespace", release.namespace]
        args += ["--create-namespace", "--values", values, *release.sets, *flags, *HISTORY_ARGS, *post_render]
        print(f"\nhelm upgrade --install {release.name} (namespace {release.namespace})...")
        with timed(f"helm upgrade {release.name}"):
            process.run(helm(*args), capture=False)


def template(release: Release, *extra: str) -> str:
    """`helm template` of release with its values, before the post-renderer: manifests.fix_up applies the same."""
    with values_file(release.values) as values:
        return manifests.helm_template(
            "--values",
            values,
            *release.sets,
            *extra,
            release=release.name,
            chart=release.chart,
            namespace=release.namespace,
        )


def installed(release: Release) -> manifests.Render:
    """Return what release's last `helm upgrade` installed, post-rendered, without hooks; objects carry their namespace.

    Not `helm template`: it renders .Release.Revision as 1, and keeps hook Jobs Helm deletes once they succeeded.
    """
    docs = manifests.documents(process.output(["helm", "get", "manifest", release.name, "-n", release.namespace]))
    for doc in docs:
        manifests.section(doc, "metadata").setdefault("namespace", release.namespace)
    charts = {manifests.key_of(doc): release.name for doc in docs}
    return manifests.Render(docs=docs, large_configmaps=[], charts=charts)
