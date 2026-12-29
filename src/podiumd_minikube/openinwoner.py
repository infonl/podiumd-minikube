"""Open Inwoner's wiring to Open Notificaties and Open Formulieren that its setup configuration has no step for.

podiumd<4.11: the abonnement on kanaal zaken, as podiumd-infra's seed.openinwoner_notifications, through a
Subscription in Open Inwoner that registers itself; podiumd 4.11's Job openinwoner-configure-zaken-webhook does it.
The Notificaties service of NotificationsConfig, which ExternalsPodiumD test-dimp's admin selects.
"""

import json

from podiumd_minikube import kube
from podiumd_minikube import manifests
from podiumd_minikube.paths import NAMESPACE

# podiumd-infra's OPENINWONER_NOTIFICATIONS (198fada): idempotent, and replaces an abonnement that differs.
SUBSCRIBE = """\
import os
from notifications.models import NotificationsAPIConfig, Subscription
from requests import HTTPError
from zgw_consumers.constants import APITypes
from zgw_consumers.models import Service
config, _ = NotificationsAPIConfig.objects.get_or_create(
    notifications_api_service=Service.objects.get(api_type=APITypes.nrc)
)
wanted = {"client_id": os.environ["CLIENT_ID"], "secret": os.environ["SECRET"], "channels": [os.environ["KANAAL"]]}
subscription, _ = Subscription.objects.get_or_create(
    callback_url=os.environ["CALLBACK_URL"], defaults={"notifications_api_config": config, **wanted}
)
current = subscription.notifications_api_config == config and all(
    getattr(subscription, key) == value for key, value in wanted.items()
)
registered = subscription._subscription
# Only a 404 means the abonnement is gone; registering on a 5xx or 401/403 would duplicate it.
status = config.get_client().get(registered).status_code if registered else 404
if status not in (200, 404):
    raise SystemExit(f"Open Notificaties answered {status} for abonnement {registered}: rerun the seed when it is up")
known = status == 200
if known and current:
    print(f"Open Inwoner already subscribed to kanaal {os.environ['KANAAL']}: {registered}")
else:
    if known:
        subscription.deregister()
    subscription.notifications_api_config = config
    for key, value in wanted.items():
        setattr(subscription, key, value)
    subscription.save()
    try:
        subscription.register()
    except HTTPError as error:
        raise SystemExit(f"Open Notificaties refused the abonnement: {error.response.text[:500]}") from error
    print(f"Open Inwoner subscribed to kanaal {os.environ['KANAAL']}: {subscription._subscription}")
"""
# Service notificaties-api comes from values.yaml's zgw_consumers.
NOTIFICATIONS_SERVICE = """\
from notifications_api_common.models import NotificationsConfig
from zgw_consumers.models import Service
notifications = NotificationsConfig.get_solo()
notifications.notifications_api_service = Service.objects.get(slug="notificaties-api")
notifications.save()
"""
# Two managers of one callback URL undo each other: podiumd's Job deletes an abonnement no Subscription refers to.
ZAKEN_WEBHOOK_JOB = "openinwoner-configure-zaken-webhook-"
# podiumd-infra's client id; the secret is local (podiumd-infra: Key Vault, at most 50 characters).
SETTINGS = {
    "CALLBACK_URL": "https://openinwoner.local/api/openzaak/notifications/webhook/zaken",
    "CLIENT_ID": "opennotificaties",
    "SECRET": "openinwonerNotificatiesSecret",  # nosec B105
    "KANAAL": "zaken",
}


# The Open Formulieren link, as test-dimp (set by hand there): a non-staff user that may view forms lists them
# (Open Formulieren's FormAPIPermissions); the form details need no authentication.
OPEN_FORMULIEREN_TOKEN = "openformulierenOpeninwonerToken"  # nosec B105  # noqa: S105 - local test token
FORMS_READER = f"""\
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from rest_framework.authtoken.models import Token
user, _ = get_user_model().objects.get_or_create(username="openinwoner")
user.user_permissions.set([Permission.objects.get(content_type__app_label="forms", codename="view_form")])
Token.objects.filter(user=user).exclude(key={OPEN_FORMULIEREN_TOKEN!r}).delete()
Token.objects.get_or_create(user=user, key={OPEN_FORMULIEREN_TOKEN!r})
print("Open Formulieren user openinwoner may view forms")
"""
FORMS_CLIENT = f"""\
from openformsclient.models import Configuration
config = Configuration.get_solo()
config.api_root = "https://openformulieren-nginx.local/api/v2/"
config.api_token = {OPEN_FORMULIEREN_TOKEN!r}
config.save()
print("Open Inwoner lists Open Formulieren's forms")
"""


def is_wanted(render: manifests.Render, other: str) -> bool:
    """Whether render runs both Open Inwoner and the Deployment other."""
    return all(render.named("Deployment", name) for name in ("openinwoner", other))


def is_subscribed_by_chart(render: manifests.Render) -> bool:
    """Whether render has podiumd's Job that subscribes Open Inwoner to kanaal zaken."""
    jobs = (manifests.name_of(doc) for doc in render.docs if doc.get("kind") == "Job")
    return any(name.startswith(ZAKEN_WEBHOOK_JOB) for name in jobs)


def _shell(app: str, script: str) -> None:
    """Run script in app's Django shell; it reaches the pod on stdin, so no secret is in argv."""
    shell = ["python", "src/manage.py", "shell"]
    kube.kubectl_shown("exec", "-i", f"deploy/{app}", "-c", app, "-n", NAMESPACE, "--", *shell, stdin=script)


def wire_notifications(*, subscribe: bool) -> None:
    """Select Open Inwoner's Notificaties service and, with subscribe, subscribe it to kanaal zaken."""
    print("\nWiring Open Inwoner to Open Notificaties...")
    seed = f"import os\nos.environ.update({json.dumps(SETTINGS)})\n{SUBSCRIBE}" if subscribe else ""
    _shell("openinwoner", NOTIFICATIONS_SERVICE + seed)


def link_open_formulieren() -> None:
    """Give Open Inwoner an Open Formulieren token that lists the forms."""
    print("\nLinking Open Inwoner to Open Formulieren...")
    _shell("openformulieren", FORMS_READER)
    _shell("openinwoner", FORMS_CLIENT)
