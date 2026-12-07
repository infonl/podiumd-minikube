"""Open Inwoner's wiring to Open Notificaties that its setup configuration has no step for.

The abonnement on kanaal zaken, as podiumd-infra's seed.openinwoner_notifications: no chart creates it, podiumd-infra
seeds it after each deploy (infra.yaml seedOpenInwonerNotifications) through a Subscription in Open Inwoner that
registers itself. The Notificaties service of NotificationsConfig, which ExternalsPodiumD test-dimp's admin selects.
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
# podiumd-infra's client id; the secret is local (podiumd-infra: Key Vault, at most 50 characters).
SETTINGS = {
    "CALLBACK_URL": "https://openinwoner.local/api/openzaak/notifications/webhook/zaken",
    "CLIENT_ID": "opennotificaties",
    "SECRET": "openinwonerNotificatiesSecret",  # nosec B105
    "KANAAL": "zaken",
}


def is_wanted(render: manifests.Render) -> bool:
    """Whether render runs both Open Inwoner and Open Notificaties."""
    return all(render.named("Deployment", name) for name in ("openinwoner", "opennotificaties"))


def wire_notifications() -> None:
    """Select the Notificaties service, subscribe to kanaal zaken; the script reaches the pod on stdin, not in argv."""
    print("\nWiring Open Inwoner to Open Notificaties (service, abonnement on kanaal zaken)...")
    script = f"{NOTIFICATIONS_SERVICE}import os\nos.environ.update({json.dumps(SETTINGS)})\n{SUBSCRIBE}"
    shell = ["python", "src/manage.py", "shell"]
    kube.kubectl_shown(
        "exec", "-i", "deploy/openinwoner", "-c", "openinwoner", "-n", NAMESPACE, "--", *shell, stdin=script
    )
