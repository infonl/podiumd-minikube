"""The BAG mock's self links name the proxy the app called, by a host Open Zaak's URLValidator accepts."""

import json

import pytest

from conftest import kubectl

from podiumd_minikube.paths import NAMESPACE

ADDRESS = "lvbag/individuelebevragingen/v2/adressen/0363200003761447"
API_PROXY = f"http://api-proxy.{NAMESPACE}.svc.cluster.local/"
OUTWAY = f"http://frankgateway-outway.{NAMESPACE}.svc.cluster.local:9080/"


def _self_link(base, path=ADDRESS):
    body = kubectl("exec", "-n", NAMESPACE, "deploy/api-proxy", "--", "curl", "-sf", f"{base}{path}")
    return json.loads(body)["_links"]["self"]["href"]


def test_bag_self_links_through_the_api_proxy_name_the_api_proxy():
    assert _self_link("http://localhost:8080/") == f"{API_PROXY}{ADDRESS}"


def test_bag_self_links_through_the_outway_name_the_outway(enabled_profiles):
    if not enabled_profiles.get("frankgateway"):
        pytest.skip("'frankgateway' profile is not deployed")
    assert _self_link(OUTWAY) == f"{OUTWAY}{ADDRESS}"


def test_the_postcode_lookup_finds_dam_1():
    body = kubectl(
        "exec", "-n", NAMESPACE, "deploy/api-proxy", "--",
        "curl", "-sf", "http://localhost:8080/lvbag/individuelebevragingen/v2/adressen?postcode=1012JS&huisnummer=1",
    )  # fmt: skip
    (address,) = json.loads(body)["_embedded"]["adressen"]
    assert (address["korteNaam"], address["woonplaatsNaam"]) == ("Dam", "Amsterdam")


@pytest.mark.parametrize("link", ["nummeraanduiding", "panden", "openbareRuimte", "woonplaats"])
def test_the_objects_dam_1_links_to_are_served(link):
    links = json.loads(
        kubectl("exec", "-n", NAMESPACE, "deploy/api-proxy", "--", "curl", "-sf", f"http://localhost:8080/{ADDRESS}")
    )["_links"]
    (target,) = links[link] if isinstance(links[link], list) else [links[link]]
    path = target["href"].removeprefix(API_PROXY)
    assert _self_link("http://localhost:8080/", path) == target["href"]
