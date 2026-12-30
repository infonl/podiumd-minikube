"""The Open Notificaties abonnement that sends Open VTB's bericht CloudEvents to OMC, as podiumd-infra's seed.

podiumd-infra's seed.omc_berichten (571a106); ExternalsPodiumD makes it by hand (upgrade guide 4.10.5-to-4.11.0
step C). A separate abonnement from OMC's zaken abonnement: with send_cloudevents that one would send its
notifications as CloudEvents too.
"""

import base64
import hashlib
import hmac
import json
import time

from podiumd_minikube import kube
from podiumd_minikube import manifests
from podiumd_minikube.objects import Doc
from podiumd_minikube.paths import NAMESPACE

# podiumd-infra's OMC_BERICHTEN: OMC checks the Bearer JWT's signature, claims and exp, and Open Notificaties keeps
# auth as written, so the seed replaces it when it no longer passes or expires soon.
SEED = """\
import base64, hashlib, hmac, json, os, time
from nrc.datamodel.models import Abonnement, CloudEventFilterGroup
callback, prefix, auth = os.environ["CALLBACK_URL"], os.environ["TYPE_SUBSTRING"], os.environ["AUTH"]
def passes(current):
    head, _, signature = current.removeprefix("Bearer ").rpartition(".")
    digest = hmac.new(os.environ["SECRET"].encode(), head.encode(), hashlib.sha256).digest()
    try:
        claims = json.loads(base64.urlsafe_b64decode(head.partition(".")[2] + "=="))
    except ValueError:
        return False
    wanted = json.loads(os.environ["CLAIMS"])
    return (
        hmac.compare_digest(signature, base64.urlsafe_b64encode(digest).rstrip(b"=").decode())
        and all(claims.get(key) == value for key, value in wanted.items())
        and claims.get("exp", 0) > time.time() + int(os.environ["RENEW_BEFORE"])
    )
found = [
    abonnement
    for abonnement in Abonnement.objects.filter(callback_url=callback, send_cloudevents=True)
    if abonnement.cloudevent_filtergroups.filter(type_substring=prefix).exists()
]
for extra in found[1:]:
    extra.delete()
if not found:
    abonnement = Abonnement.objects.create(callback_url=callback, auth=auth, send_cloudevents=True)
    CloudEventFilterGroup.objects.create(abonnement=abonnement, type_substring=prefix)
    print(f"Open Notificaties abonnement {abonnement.uuid} sends {prefix}* CloudEvents to {callback}")
elif passes(found[0].auth):
    print(f"Open Notificaties abonnement {found[0].uuid} already sends {prefix}* CloudEvents to {callback}")
else:
    found[0].auth = auth
    found[0].save(update_fields=["auth"])
    print(f"Open Notificaties abonnement {found[0].uuid}: auth renewed for {callback}")
"""
CALLBACK_URL = "https://omc.local/Events/Listen"
BERICHT_EVENTS = "nl.overheid.berichten."
# OMC's settings in its ConfigMap and Secret omc: the token's claims and the secret it is signed with.
CLAIMS = {
    "iss": "OMC_AUTH_JWT_ISSUER",
    "aud": "OMC_AUTH_JWT_AUDIENCE",
    "userId": "OMC_AUTH_JWT_USERID",
    "userName": "OMC_AUTH_JWT_USERNAME",
}
TOKEN_VALIDITY = 365 * 24 * 3600
RENEW_BEFORE = 30 * 24 * 3600


def is_wanted(render: manifests.Render) -> bool:
    """Whether render runs OMC, Open VTB and Open Notificaties."""
    return all(render.named("Deployment", name) for name in ("omc", "openvtb", "opennotificaties"))


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def hs256_jwt(claims: Doc, secret: str) -> str:
    """Return claims as a JWT signed with HS256."""
    head = ".".join(
        _base64url(json.dumps(part, separators=(",", ":")).encode())
        for part in ({"alg": "HS256", "typ": "JWT"}, claims)
    )
    signature = hmac.new(secret.encode(), head.encode(), hashlib.sha256).digest()
    return f"{head}.{_base64url(signature)}"


def seed_berichten() -> None:
    """Keep the Open Notificaties abonnement that sends Open VTB's bericht CloudEvents to OMC."""
    print("\nSubscribing OMC to Open VTB's bericht CloudEvents...")
    config: dict[str, str] = kube.get_json("configmap", "omc", "-n", NAMESPACE).get("data") or {}
    settings = config | kube.secret_data("omc")
    secret = settings["OMC_AUTH_JWT_SECRET"]
    claims = {claim: settings[key] for claim, key in CLAIMS.items()}
    now = int(time.time())
    sent = {
        "CALLBACK_URL": CALLBACK_URL,
        "TYPE_SUBSTRING": BERICHT_EVENTS,
        "AUTH": f"Bearer {hs256_jwt(claims | {'iat': now, 'exp': now + TOKEN_VALIDITY}, secret)}",
        "SECRET": secret,
        "CLAIMS": json.dumps(claims),
        "RENEW_BEFORE": str(RENEW_BEFORE),
    }
    kube.django_shell("opennotificaties", f"import os\nos.environ.update({json.dumps(sent)})\n{SEED}")
