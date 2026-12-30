"""podiumd_minikube.omc: the abonnement of Open VTB's bericht CloudEvents to OMC."""

import base64
import hashlib
import hmac
import json

from conftest import FakeRun

from podiumd_minikube import manifests
from podiumd_minikube import omc
from podiumd_minikube.objects import Doc


def _render(*names: str) -> manifests.Render:
    return manifests.Render(
        docs=[{"kind": "Deployment", "metadata": {"name": name}} for name in names], large_configmaps=[]
    )


def _decoded(part: str) -> Doc:
    return json.loads(base64.urlsafe_b64decode(f"{part}=="))


def test_wanted_only_with_omc_open_vtb_and_open_notificaties():
    assert omc.is_wanted(_render("omc", "openvtb", "opennotificaties"))
    assert not omc.is_wanted(_render("omc", "opennotificaties"))


def test_hs256_jwt_is_signed_with_the_secret():
    token = omc.hs256_jwt({"aud": "omc"}, "s")
    head, _, signature = token.rpartition(".")
    digest = hmac.new(b"s", head.encode(), hashlib.sha256).digest()
    assert signature == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert _decoded(head.split(".")[0]) == {"alg": "HS256", "typ": "JWT"}
    assert _decoded(head.split(".")[1]) == {"aud": "omc"}


def test_seed_sends_omcs_claims_and_secret_on_stdin(fake_run: FakeRun):
    settings = {key: key.lower() for key in omc.CLAIMS.values()}
    fake_run.on("kubectl", "get", "configmap", "omc", stdout=json.dumps({"data": settings}))
    secret = base64.b64encode(b"jwt-secret").decode()
    fake_run.on("kubectl", "get", "secret", "omc", stdout=json.dumps({"data": {"OMC_AUTH_JWT_SECRET": secret}}))
    omc.seed_berichten()
    (shell,) = fake_run.ran("kubectl", "exec", "-i", "deploy/opennotificaties")
    assert "jwt-secret" not in " ".join(shell)
    script = fake_run.stdins[-1]
    assert script is not None
    assert script.endswith(omc.SEED)
    sent = json.loads(script.split("os.environ.update(", 1)[1].split(")\n", 1)[0])
    assert sent["CALLBACK_URL"] == omc.CALLBACK_URL
    assert sent["SECRET"] == "jwt-secret"
    claims = _decoded(sent["AUTH"].removeprefix("Bearer ").split(".")[1])
    assert claims["aud"] == "omc_auth_jwt_audience"
    assert claims["exp"] - claims["iat"] == omc.TOKEN_VALIDITY
