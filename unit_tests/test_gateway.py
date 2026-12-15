"""podiumd_minikube.gateway: installing NGF and applying the Gateway and the routes from the rendered Ingresses."""

import json

import pytest
import yaml

from conftest import FakeRun

from podiumd_minikube import edge_access
from podiumd_minikube import gateway
from podiumd_minikube.objects import Doc
from podiumd_minikube.paths import EDGE_NAMESPACE
from podiumd_minikube.process import UserError


def _ingress(host: str, service: str, port: dict[str, object], annotations: dict[str, str] | None = None) -> Doc:
    backend = {"service": {"name": service, "port": port}}
    return {
        "kind": "Ingress",
        "metadata": {"name": host, "annotations": annotations},
        "spec": {"rules": [{"host": host, "http": {"paths": [{"backend": backend}]}}]},
    }


def test_routes_follow_externalspodiumd_and_resolve_named_ports():
    keycloak_service: Doc = {
        "kind": "Service",
        "metadata": {"name": "keycloak"},
        "spec": {"ports": [{"name": "http", "port": 8080}]},
    }
    docs = [
        keycloak_service,
        _ingress("keycloak.local", "keycloak", {"name": "http"}),
        _ingress("openarchiefbeheer-web.local", "openarchiefbeheer-nginx", {"number": 80}),
        _ingress("openarchiefbeheer-ui.local", "openarchiefbeheer-nginx", {"number": 80}),
    ]
    objects = gateway.route_manifests(docs)
    services = {o["metadata"]["name"]: o for o in objects if o["kind"] == "Service"}
    routes = {o["metadata"]["name"]: o for o in objects if o["kind"] == "HTTPRoute"}
    assert set(services) == {"keycloak", "openarchiefbeheer-nginx"}
    assert services["keycloak"]["spec"]["externalName"] == "keycloak.podiumd.svc.cluster.local"
    assert set(routes) == {"hr-keycloak", "hr-openarchiefbeheer-web", "hr-openarchiefbeheer-ui"}
    rule = routes["hr-keycloak"]["spec"]["rules"][0]
    assert rule["backendRefs"] == [{"name": "keycloak", "port": 8080}]
    assert rule["filters"][0] == {"type": "URLRewrite", "urlRewrite": {"hostname": "keycloak.local"}}
    assert rule["filters"][2]["responseHeaderModifier"]["set"] == [
        {"name": "Strict-Transport-Security", "value": "max-age=31536000"},
        {"name": "X-Content-Type-Options", "value": "nosniff"},
    ]


def test_routes_add_the_security_header_defaults_and_the_office_addin_its_own():
    docs = [
        _ingress("zac.local", "zac", {"number": 8080}),
        _ingress("office-addin.local", "zgw-office-addin-frontend", {"number": 80}),
    ]
    routes = {o["metadata"]["name"]: o for o in gateway.route_manifests(docs) if o["kind"] == "HTTPRoute"}
    defaults = edge_access.extension(gateway.SECURITY_HEADERS)
    assert routes["hr-zac"]["spec"]["rules"][0]["filters"][-1] == defaults
    assert routes["hr-office-addin"]["spec"]["rules"][0]["filters"][-1] == edge_access.extension(
        gateway.OFFICE_ADDIN_HEADERS
    )


def test_security_header_defaults_add_a_header_only_where_the_app_sent_none():
    defaults, addin = gateway.security_headers_manifests()
    snippets = {s["context"]: s["value"] for s in defaults["spec"]["snippets"]}
    assert (
        'map "$upstream_http_x_frame_options|$upstream_http_content_security_policy" $podiumd_frame_options'
        in snippets["http"]
    )
    assert "add_header X-Frame-Options $podiumd_frame_options always;" in snippets["http.server.location"]
    assert "proxy_hide_header X-XSS-Protection;" in snippets["http.server.location"]
    addin_snippets = {s["context"]: s["value"] for s in addin["spec"]["snippets"]}
    assert "frame-ancestors 'self' https://*.officeapps.live.com" in addin_snippets["http"]
    assert "proxy_hide_header X-Frame-Options;" in addin_snippets["http.server.location"]


def test_forwarded_host_annotation_replaces_the_host_sent_upstream():
    annotations = {gateway.FORWARDED_HOST_ANNOTATION: "keycloak-admin.local"}
    docs = [_ingress("keycloak.local", "keycloak", {"number": 8080}, annotations)]
    route = next(o for o in gateway.route_manifests(docs) if o["kind"] == "HTTPRoute")
    assert route["spec"]["hostnames"] == ["keycloak.local"]
    rewrite, headers, _, _ = route["spec"]["rules"][0]["filters"]
    assert rewrite["urlRewrite"]["hostname"] == "keycloak-admin.local"
    assert {"name": "X-Forwarded-Host", "value": "keycloak-admin.local"} in headers["requestHeaderModifier"]["set"]


def test_install_crds_applies_the_gateway_api_release(fake_run: FakeRun):
    gateway.install_crds()
    assert fake_run.ran("kubectl", "apply", "-f")[0][-1].endswith("/v1.5.1/standard-install.yaml")


def test_install_applies_ngfs_crds_then_upgrades_ngf_with_the_cluster_dns(
    fake_run: FakeRun, monkeypatch: pytest.MonkeyPatch
):
    refreshed: list[bool] = []
    monkeypatch.setattr(edge_access, "refresh_database", lambda: refreshed.append(True))
    fake_run.on("helm", "show", "crds", stdout="kind: CustomResourceDefinition\n")
    fake_run.on("kubectl", "get", "svc", "kube-dns", stdout="10.96.0.10")
    gateway.install()
    server_side = fake_run.calls.index(["kubectl", "apply", "--server-side", "--force-conflicts", "-f", "-"])
    assert fake_run.stdins[server_side] == "kind: CustomResourceDefinition\n"
    upgrade = fake_run.calls.index(fake_run.ran("helm", "upgrade")[0])
    assert fake_run.calls[upgrade][3:5] == [gateway.NGF_RELEASE, gateway.NGF_CHART]
    values = yaml.safe_load(fake_run.stdins[upgrade] or "")
    assert values["nginx"]["config"]["dnsResolver"]["addresses"] == [{"type": "IPAddress", "value": "10.96.0.10"}]
    assert values["nginx"]["service"] == {"type": "ClusterIP"}
    assert values["nginx"]["config"]["rewriteClientIP"]["trustedAddresses"] == [
        {"type": "CIDR", "value": "10.244.0.0/16"}
    ]
    assert values["nginx"]["config"]["disableHTTP2"] is True
    assert values["nginx"]["image"]["repository"].endswith("/nginx-geoip2")
    assert values["nginx"]["container"]["volumeMounts"] == [
        {"name": edge_access.CLAIM, "mountPath": edge_access.MOUNT, "readOnly": True}
    ]
    assert values["nginxGateway"]["snippets"] == {"enable": True}
    assert refreshed == [True]


def test_route_to_an_unknown_port_name_is_an_error():
    with pytest.raises(UserError, match="Ingress backend zac:http: no such Service port"):
        gateway.route_manifests([_ingress("zac.local", "zac", {"name": "http"})])


NGF_SERVICE = gateway.NGF_SERVICE
CLUSTER_IP = ("kubectl", "get", "svc", NGF_SERVICE, "-n", EDGE_NAMESPACE, "-o", "jsonpath={.spec.clusterIP}")


@pytest.fixture
def edge(request: pytest.FixtureRequest, fake_run: FakeRun) -> FakeRun:
    """NGF installed behind the WAF (another ClusterIP); each wait probes once; only a stale route is live."""
    request.getfixturevalue("poll_once")
    request.getfixturevalue("monkeypatch")
    fake_run.on(*CLUSTER_IP, stdout="10.96.12.34")
    for kind in ("service", "proxysettingspolicy", "clientsettingspolicy", "snippetspolicy", "snippetsfilter"):
        fake_run.on("kubectl", "get", kind, "-n", EDGE_NAMESPACE, stdout='{"items": []}')
    live = {"items": [{"metadata": {"name": "hr-zac"}}, {"metadata": {"name": "hr-old"}}]}
    fake_run.on("kubectl", "get", "httproute", "-n", EDGE_NAMESPACE, stdout=json.dumps(live))
    return fake_run


def test_apply_applies_the_edge_and_deletes_routes_no_longer_rendered(
    edge: FakeRun, capsys: pytest.CaptureFixture[str]
):
    gateway.apply([_ingress("zac.local", "zac", {"number": 8080})], ["zac.local"])
    applied = list(
        yaml.safe_load_all(
            edge.stdins[edge.calls.index(["kubectl", "apply", "--server-side", "--force-conflicts", "-f", "-"])] or ""
        )
    )
    assert [doc["kind"] for doc in applied] == [
        "Certificate", "Gateway", "ProxySettingsPolicy", "ClientSettingsPolicy", "SnippetsFilter",
        "SnippetsFilter", "Service", "HTTPRoute",
    ]  # fmt: skip
    assert applied[0]["spec"]["dnsNames"] == ["zac.local"]
    assert edge.ran("kubectl", "delete") == [["kubectl", "delete", "httproute", "hr-old", "-n", EDGE_NAMESPACE]]
    assert edge.ran("kubectl", "wait")
    assert "deleted HTTPRoute hr-old (no longer rendered)" in capsys.readouterr().out
    assert not edge.ran("kubectl", "delete", "svc")


def test_apply_recreates_a_backend_service_with_another_target(edge: FakeRun, capsys: pytest.CaptureFixture[str]):
    live = [
        {"metadata": {"name": "zac"}, "spec": {"externalName": "zac.old.svc.cluster.local"}},
        {"metadata": {"name": "kept"}, "spec": {"externalName": "kept.podiumd.svc.cluster.local"}},
    ]
    edge.on("kubectl", "get", "service", "-n", EDGE_NAMESPACE, stdout=json.dumps({"items": live}))
    docs = [_ingress("zac.local", "zac", {"number": 8080}), _ingress("kept.local", "kept", {"number": 8080})]
    gateway.apply(docs, ["zac.local", "kept.local"])
    deleted = edge.ran("kubectl", "delete")
    assert ["kubectl", "delete", "service", "zac", "-n", EDGE_NAMESPACE] in deleted
    assert edge.calls.index(deleted[-1]) < edge.calls.index(
        ["kubectl", "apply", "--server-side", "--force-conflicts", "-f", "-"]
    )
    assert "deleted Service zac (retargeted)" in capsys.readouterr().out
    assert not [call for call in deleted if "kept" in call]


def test_apply_frees_the_edge_ip_from_ngfs_service_from_before_the_waf(edge: FakeRun):
    edge.on(*CLUSTER_IP, stdout=gateway.EDGE_CLUSTER_IP)
    edge.on("kubectl", "delete", "svc", NGF_SERVICE)
    gateway.apply([], [])
    assert ["kubectl", "delete", "svc", NGF_SERVICE, "-n", EDGE_NAMESPACE] in edge.calls


@pytest.mark.parametrize(
    ("absent", "message"),
    [
        (("kubectl", "get", f"deployment/{gateway.NGF_RELEASE}"), "NGINX Gateway Fabric is not in namespace"),
        (("kubectl", "get", f"service/{NGF_SERVICE}"), "NGF created no Service"),
    ],
)
def test_apply_stops_when_the_edge_does_not_come_up(edge: FakeRun, absent: tuple[str, ...], message: str):
    edge.on(*absent, returncode=1)
    with pytest.raises(UserError, match=message):
        gateway.apply([], [])


def test_apply_on_a_geoip2_data_plane_adds_the_geoblock_and_guards_admin(
    edge: FakeRun, monkeypatch: pytest.MonkeyPatch
):
    refreshed: list[bool] = []
    monkeypatch.setattr(edge_access, "refresh_database", lambda: refreshed.append(True))
    edge.on("kubectl", "get", "deployment", NGF_SERVICE, stdout=gateway.geoip2_image())
    gateway.apply([_ingress("openzaak.local", "openzaak-nginx", {"number": 80})], ["openzaak.local"])
    applied = list(
        yaml.safe_load_all(
            edge.stdins[edge.calls.index(["kubectl", "apply", "--server-side", "--force-conflicts", "-f", "-"])] or ""
        )
    )
    kinds = [doc["kind"] for doc in applied]
    assert kinds.count("SnippetsPolicy") == 1
    assert "SnippetsFilter" in kinds
    route = next(doc for doc in applied if doc["kind"] == "HTTPRoute")
    admin, catch_all = route["spec"]["rules"]
    assert admin["matches"][0]["path"]["value"] == "/admin"
    assert admin["filters"][0] == edge_access.extension()
    assert edge_access.extension() not in catch_all["filters"]
    assert refreshed == [True]
