"""podiumd_minikube.chart: objecten shape and bundled images from the podiumd tarball."""

from pathlib import Path

from conftest import make_tgz

from podiumd_minikube import chart


def test_objecten_shape_is_classic_without_openobject(tmp_path: Path):
    make_tgz(tmp_path / "podiumd-4.9.3.tgz", {"podiumd/charts/objecten/Chart.yaml": ""})
    shape = chart.objecten_shape(tmp_path)
    assert not shape.merged
    assert "podiumd.objecttypen.enabled=true" in shape.sets


def test_objecten_shape_is_classic_before_any_fetch(tmp_path: Path):
    assert not chart.objecten_shape(tmp_path).merged


def test_objecten_shape_is_merged_with_openobject(tmp_path: Path):
    make_tgz(tmp_path / "podiumd-5.0.0.tgz", {"podiumd/charts/openobject/Chart.yaml": ""})
    shape = chart.objecten_shape(tmp_path)
    assert shape.merged
    assert "objecten.merged=true" in shape.sets


def test_full_profile_sets_drop_openvtb_without_its_subchart(tmp_path: Path):
    make_tgz(tmp_path / "podiumd-4.9.4.tgz", {"podiumd/charts/objecten/Chart.yaml": ""})
    sets = chart.full_profile_sets(tmp_path)
    assert "podiumd.openvtb.enabled=true" not in sets
    assert len(sets) == len(chart.FULL_PROFILE_SETS) - 2 + len(chart.objecten_shape(tmp_path).sets)
    assert "podiumd.zaakbrug.enabled=true" in sets


def test_full_profile_sets_keep_openvtb_with_its_subchart(tmp_path: Path):
    make_tgz(tmp_path / "podiumd-4.10.0.tgz", {"podiumd/charts/openvtb/Chart.yaml": ""})
    assert chart.full_profile_sets(tmp_path)[: len(chart.FULL_PROFILE_SETS)] == chart.FULL_PROFILE_SETS


def test_bundled_image_sets_come_from_podiumds_values(tmp_path: Path):
    podiumd_values = """\
global:
  images:
    busybox: {repository: library/busybox, tag: "1.38.0-glibc@sha256:aa"}
    nginx: {repository: nginxinc/nginx-unprivileged, tag: "1.31.6"}
keycloak-operator:
  jobs:
    ensurePodiumdAdminUser:
      initImage: {repository: python, tag: "3.14.7-slim"}
keycloak:
  keycloakConfigCli:
    image: {registry: docker.io, repository: adorsys/keycloak-config-cli, tag: "6.5.1-26.5.5"}
"""
    assert chart.bundled_image_sets(tmp_path) == []
    make_tgz(tmp_path / "podiumd-4.10.0.tgz", {"podiumd/values.yaml": podiumd_values})
    assert chart.bundled_image_sets(tmp_path) == [
        "--set", "images.busybox=library/busybox:1.38.0-glibc@sha256:aa",
        "--set", "images.nginx=nginxinc/nginx-unprivileged:1.31.6", "--set", "images.python=python:3.14.7-slim",
        "--set", "images.keycloakConfigCli=docker.io/adorsys/keycloak-config-cli:6.5.1-26.5.5",
    ]  # fmt: skip


def test_with_podiumd_env_puts_podiumds_entries_first_and_ours_win():
    ours = {"openzaak": {"extraEnvVars": [{"name": "A", "value": "ours"}, {"name": "C", "value": "c"}]}, "other": 1}
    defaults = {"openzaak": {"extraEnvVars": [{"name": "A", "value": "podiumd"}, {"name": "B", "value": "b"}]}}
    values = chart.with_podiumd_env(ours, defaults)
    assert values["openzaak"]["extraEnvVars"] == [
        {"name": "B", "value": "b"},
        {"name": "A", "value": "ours"},
        {"name": "C", "value": "c"},
    ]
    assert values["other"] == 1


def test_with_podiumd_env_moves_ours_to_append_where_podiumd_merges():
    ours = {"openzaak": {"enabled": True, "extraEnvVars": [{"name": "A", "value": "ours"}]}}
    template = '{{ include "podiumd.appExtraEnv" . }}'
    defaults = {"openzaak": {"extraEnvVars": template}}
    assert chart.with_podiumd_env(ours, defaults) == {
        "openzaak": {"enabled": True, "extraEnvVars": template, "extraEnvVarsAppend": [{"name": "A", "value": "ours"}]}
    }


def test_with_podiumd_env_leaves_apps_without_our_list():
    defaults = {"openklant": {"extraEnvVars": [{"name": "B", "value": "b"}]}}
    assert chart.with_podiumd_env({"openklant": {"enabled": True}}, defaults) == {"openklant": {"enabled": True}}


def test_with_podiumd_frankgateway_nulls_keys_podiumd_lacks():
    ours = {"frankgateway": {"enabled": True, "etcd": {"replicas": 1}, "admin": {"adminKey": "a"}}, "other": 1}
    defaults = {"frankgateway": {"enabled": False, "admin": {"adminKey": ""}}}
    assert chart.with_podiumd_frankgateway(ours, defaults) == {
        "frankgateway": {"enabled": True, "etcd": None, "admin": {"adminKey": "a"}},
        "other": 1,
    }
    assert chart.with_podiumd_frankgateway(ours, {}) == ours
