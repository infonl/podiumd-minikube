"""podiumd_minikube.edge_access: accp-dimp's geoblock and admin allowlist, open to every RFC 1918 client."""

import pytest

from podiumd_minikube import edge_access


@pytest.mark.parametrize(
    ("service", "host", "guard"),
    [
        ("openzaak-nginx", "openzaak.local", "admin"),
        ("objecten-nginx", "objecten.local", "admin"),
        ("openvtb", "openvtb.local", "admin"),
        ("opennotificaties", "opennotificaties.local", "admin"),
        ("zac-nginx", "zac.local", ""),
        ("keycloak-service", "keycloak.local", "admin"),
        ("keycloak-service", "keycloak-admin.local", "all"),
        ("monitoring-logging-grafana", "grafana.local", "all"),
        ("zac", "zac.local", ""),
    ],
)
def test_guard_follows_accps_admin_routes(service: str, host: str, guard: str):
    assert edge_access.guard(service, host) == guard


def test_allowlist_admits_rfc1918_before_deny_all():
    allowlist = edge_access.manifests({"kind": "Gateway"}, {})[1]
    value: str = allowlist["spec"]["snippets"][0]["value"]
    lines = value.splitlines()
    assert lines[-1] == "deny all;"
    assert all(f"allow {cidr};" in lines[:-1] for cidr in edge_access.RFC1918)


def test_geoblock_lets_the_internal_ranges_through_and_blocks_the_rest_with_403():
    geoblock, _allowlist = edge_access.manifests({"kind": "Gateway", "name": "public-gateway"}, {"a": "b"})
    assert "load_module" not in str(geoblock)
    http, server = geoblock["spec"]["snippets"]
    assert f"geoip2 {edge_access.MOUNT}/{edge_access.DATABASE} " in http["value"]
    assert all(f"    {cidr} 1;" in http["value"] for cidr in edge_access.RFC1918)
    assert "return 403;" in server["value"]
    assert geoblock["metadata"]["labels"] == {"a": "b"}
