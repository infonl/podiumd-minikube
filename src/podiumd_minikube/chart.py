"""Facts read from the vendored dependency tarballs in charts/."""

import functools
import itertools
import tarfile

from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import cast

from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import parse_yaml
from podiumd_minikube.paths import CHARTS_DIR

# The metrics profile: monitoring-logging and the exporters it scrapes, as kees00 and
# ExternalsPodiumD. Their ServiceMonitors need the monitoring CRDs (+460 MiB on
# kube-apiserver), so the exporters never come without it.
METRICS_SETS = [
    "--set", "metrics.enabled=true",
    "--set", "podiumd.keycloak.config.clients.monitoring.enabled=true",
    "--set", "podiumd.clamav.metrics.enabled=true",
    "--set", "podiumd.clamav.metrics.serviceMonitor.enabled=true",
    "--set", "podiumd.redis-operator.redis-ha.redisExporter.enabled=true",
    "--set", "podiumd.redis-operator.redis-ha.redisExporter.podMonitor.enabled=true",
    "--set", "podiumd.eck-operator.podMonitor.enabled=true",
    "--set", "podiumd.frankgateway.metrics.enabled=true",
    "--set", "podiumd.frankgateway.metrics.serviceMonitor.enabled=true",
    # As the chart's values-enable-observability.yaml: the render fails without the 9101 ports.
    "--set", "podiumd.openbao.serverTelemetry.serviceMonitor.enabled=true",
    "--set", "podiumd.openbao.server.extraPorts[0].name=metrics",
    "--set", "podiumd.openbao.server.extraPorts[0].containerPort=9101",
    "--set", "podiumd.openbao.server.service.extraPorts[0].name=metrics",
    "--set", "podiumd.openbao.server.service.extraPorts[0].port=9101",
    "--set", "podiumd.openbao.server.service.extraPorts[0].targetPort=9101",
]  # fmt: skip
# The switches only: OpenBao's ports without its telemetry listener would point at nothing.
NO_METRICS_SETS = [
    item
    for flag, arg in zip(METRICS_SETS[::2], METRICS_SETS[1::2], strict=True)
    if arg.endswith("=true")
    for item in (flag, arg.replace("=true", "=false"))
]

# deploy --skip-roles: keycloak.config.skipRoles/skipGroups true, the chart default: the realm
# import creates no realm or client roles and no groups; pabc-keycloak-groups-job adds PABC's.
# Only a fresh realm shows the difference (nothing removes existing roles).
SKIP_ROLES_SETS = [
    "--set", "podiumd.keycloak.config.skipRoles=true",
    "--set", "podiumd.keycloak.config.skipGroups=true",
]  # fmt: skip

# deploy --otel: the apps' OpenTelemetry metrics, as ExternalsPodiumD dim1, info and mayk and
# the chart's values-enable-observability.yaml, into monitoring-logging's collector (so with the
# metrics profile). Opt-in: about 50 MiB per Maykin web pod. ZAC reads its endpoint only with its
# own collector subchart enabled; renamed (its default name is the shared collector's), its
# Deployment dropped by manifests.is_unused_zac_collector.
OTEL_COLLECTOR = "http://monitoring-logging-opentelemetry-collector.monitoring:4317"
OTEL_APPS = ("openzaak", "opennotificaties", "objecten", "openklant", "openformulieren", "openinwoner")
OTEL_SETTINGS = (
    ("disabled", "false"),
    ("exporterOtlpEndpoint", OTEL_COLLECTOR),
    ("exporterOtlpProtocol", "grpc"),
    ("exporterOtlpMetricsInsecure", "true"),
    ("metricExportInterval", "60000"),
    ("metricExportTimeout", "10000"),
)
OTEL_SETS = [
    *METRICS_SETS,
    *itertools.chain.from_iterable(
        ("--set", f"podiumd.{app}.settings.otel.{key}={value}") for app in OTEL_APPS for key, value in OTEL_SETTINGS
    ),
    "--set", "podiumd.zac.opentelemetry-collector.enabled=true",
    "--set", "podiumd.zac.opentelemetry-collector.fullnameOverride=zac-opentelemetry-collector",
    "--set", f"podiumd.zac.opentelemetry_zaakafhandelcomponent.endpoint={OTEL_COLLECTOR}",
]  # fmt: skip

# Profiles `deploy --full` turns on; provision-cluster pre-pulls their images too.
FULL_PROFILE_SETS = [
    "--set", "podiumd.objecten.enabled=true",
    "--set", "podiumd.opennotificaties.enabled=true",
    "--set", "podiumd.openarchiefbeheer.enabled=true",
    "--set", "podiumd.openformulieren.enabled=true",
    *METRICS_SETS,
    "--set", "podiumd.openinwoner.enabled=true",
    "--set", "podiumd.eck-operator.enabled=true",
    "--set", "podiumd.ita.enabled=true",
    "--set", "podiumd.kiss.enabled=true", "--set", "podiumd.kiss-eck.enabled=true",
    "--set", "podiumd.referentielijsten.enabled=true",
    "--set", "podiumd.openbeheer.enabled=true",
    "--set", "podiumd.frankgateway.enabled=true",
    "--set", "podiumd.openbao.enabled=true",
    "--set", "podiumd.clamav.enabled=true",
    "--set", "podiumd.omc.enabled=true",
    "--set", "podiumd.openvtb.enabled=true",
    "--set", "podiumd.zaakbrug.enabled=true",
    "--set", "podiumd.zgw-office-addin.enabled=true",
]  # fmt: skip


def tarball(chart: str, charts_dir: Path = CHARTS_DIR) -> Path | None:
    """charts/<chart>-*.tgz, or None before `helm dependency update` fetched it."""
    return next(iter(sorted(charts_dir.glob(f"{chart}-*.tgz"))), None)


# Our own Jobs' images, from podiumd's values.yaml: values key -> path there.
BUNDLED_IMAGES = {
    "busybox": ("global", "images", "busybox"),
    "nginx": ("global", "images", "nginx"),
    "python": ("keycloak-operator", "jobs", "ensurePodiumdAdminUser", "initImage"),
    "keycloakConfigCli": ("keycloak", "keycloakConfigCli", "image"),
}


@functools.cache
def _files_of(version: tuple[Path, int]) -> dict[str, bytes]:
    """Return every file of the tarball (path, mtime) by path, read in one pass (podiumd's: 0.15 s)."""
    with tarfile.open(version[0]) as archive:
        return {member.name: archive.extractfile(member).read() for member in archive if member.isfile()}  # pyright: ignore[reportOptionalMemberAccess]


def member_names(tgz: Path) -> list[str]:
    """Paths of all files in tgz."""
    return list(_files_of((tgz, tgz.stat().st_mtime_ns)))


def member_text(tgz: Path, name: str) -> str | None:
    """Content of file name in tgz, or None when absent."""
    content = _files_of((tgz, tgz.stat().st_mtime_ns)).get(name)
    return None if content is None else content.decode()


def bundled_image_sets(charts_dir: Path = CHARTS_DIR) -> list[str]:
    """--set images.<key>=<repository>:<tag> for BUNDLED_IMAGES; none before a fetch.

    Without them the templates fail on `required`.
    """
    tgz = tarball("podiumd", charts_dir)
    text = member_text(tgz, "podiumd/values.yaml") if tgz else None
    if text is None:
        return []
    podiumd_values = parse_yaml(text) or {}
    sets: list[str] = []
    for key, path in BUNDLED_IMAGES.items():
        image = podiumd_values
        for step in path:
            image = image[step]
        registry = f"{image['registry']}/" if image.get("registry") else ""
        sets += ["--set", f"images.{key}={registry}{image['repository']}:{image['tag']}"]
    return sets


def merged(base: object, override: object) -> object:
    """override deep-merged onto base, as Helm merges values: maps per key, everything else replaced."""
    if isinstance(base, dict) and isinstance(override, dict):
        old = cast("Doc", base)
        new = cast("Doc", override)
        result = dict(old)
        for key, value in new.items():
            result[key] = merged(old.get(key), value)
        return result
    return cast("object", base if override is None else override)


def podiumd_defaults(charts_dir: Path = CHARTS_DIR) -> Doc:
    """podiumd's values.yaml with each subchart's own defaults under its key, as podiumd's templates see them.

    Empty before a fetch.
    """
    tgz = tarball("podiumd", charts_dir)
    text = member_text(tgz, "podiumd/values.yaml") if tgz else None
    if tgz is None or text is None:
        return {}
    values: Doc = parse_yaml(text) or {}
    for dependency in (parse_yaml(member_text(tgz, "podiumd/Chart.yaml") or "") or {}).get("dependencies", []):
        own = member_text(tgz, f"podiumd/charts/{dependency['name']}/values.yaml")
        key = dependency.get("alias") or dependency["name"]
        if own is not None:
            values[key] = merged(parse_yaml(own) or {}, values.get(key))
    return values


def with_podiumd_env(values: Doc, defaults: Doc) -> Doc:
    """Return values with podiumd's own extraEnvVars of each app before ours, ours winning per name.

    Helm replaces lists, and podiumd's render fails without its entries (helm-charts #855: REDIS_PASSWORD).
    Where podiumd's extraEnvVars is its merge template (4.11), ours go to extraEnvVarsAppend, which it
    merges the same way.
    """
    result = dict(values)
    for key, app in values.items():
        own = _env_list(app)
        if own:
            result[key] = {**cast("Doc", app), **_merged_env(own, defaults.get(key))}
    return result


def with_podiumd_frankgateway(values: Doc, defaults: Doc) -> Doc:
    """Return values with null for the frankgateway keys that podiumd's values lack.

    podiumd<4.11: 4.10 needs admin keys and runs etcd; 4.11's render fails while admin, dashboard or etcd is set.
    Null, not left out: Helm would take them from this chart's values.yaml in the umbrella render.
    """
    ours = values.get("frankgateway")
    known = defaults.get("frankgateway")
    if not isinstance(ours, dict) or not isinstance(known, dict):
        return values
    dropped = dict.fromkeys(set(cast("Doc", ours)) - set(cast("Doc", known)))
    return {**values, "frankgateway": {**cast("Doc", ours), **dropped}}


def _merged_env(own: list[Doc], default: object) -> Doc:
    """Return the env values that give the app podiumd's entries of default and own."""
    template = _env_value(default)
    if isinstance(template, str):
        return {"extraEnvVars": template, "extraEnvVarsAppend": own}
    # podiumd<4.11: podiumd's extraEnvVars is a plain list.
    names = {item["name"] for item in own}
    return {"extraEnvVars": [item for item in _env_list(default) if item["name"] not in names] + own}


def _env_value(app: object) -> object:
    """Return app's extraEnvVars, None when app is no mapping or has none."""
    return cast("Doc", app).get("extraEnvVars") if isinstance(app, dict) else None


def _env_list(app: object) -> list[Doc]:
    """Return app's extraEnvVars list, empty when it has none or podiumd's template."""
    value = _env_value(app)
    return cast("list[Doc]", value) if isinstance(value, list) else []


@dataclass(frozen=True)
class ObjectenShape:
    """Which objecten/objecttypen chart layout the selected podiumd version ships.

    classic: separate objecten and objecttypen subcharts. merged: one
    openobject subchart serving both APIs (aliased to the values key
    "objecten"); objecttypen then needs a DNS and an Ingress alias.
    """

    merged: bool
    sets: list[str] = field(default_factory=list[str])


def objecten_shape(charts_dir: Path = CHARTS_DIR) -> ObjectenShape:
    """Return the objecten shape from the podiumd tarball's contents, not its version (a checkout has none)."""
    tgz = tarball("podiumd", charts_dir)
    names = member_names(tgz) if tgz else []
    if any(name.startswith("podiumd/charts/openobject/") for name in names):
        return ObjectenShape(
            merged=True,
            sets=["--set", "objecten.merged=true"],
        )
    # podiumd<4.10: separate objecten and objecttypen subcharts.
    return ObjectenShape(
        merged=False, sets=["--set", "podiumd.objecttypen.enabled=true", "--set", "objecten.merged=false"]
    )


def full_profile_sets(charts_dir: Path = CHARTS_DIR) -> list[str]:
    """FULL_PROFILE_SETS and the objecten shape's sets, without a profile the podiumd tarball has no subchart for."""
    tgz = tarball("podiumd", charts_dir)
    names = member_names(tgz) if tgz else []
    sets = [*FULL_PROFILE_SETS, *objecten_shape(charts_dir).sets]
    # podiumd<4.10: no openvtb subchart.
    if tgz and not any(name.startswith("podiumd/charts/openvtb/") for name in names):
        index = sets.index("podiumd.openvtb.enabled=true")
        sets = [*sets[: index - 1], *sets[index + 1 :]]
    return sets


def everything_args(charts_dir: Path = CHARTS_DIR) -> list[str]:
    """helm args that render every profile: all images and hosts the chart can have."""
    return [*full_profile_sets(charts_dir), *bundled_image_sets(charts_dir)]
