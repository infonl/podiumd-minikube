"""podiumd_minikube.openinwoner: Open Inwoner's wiring to Open Notificaties and Open Formulieren."""

from conftest import FakeRun

from podiumd_minikube import manifests
from podiumd_minikube import openinwoner


def _render(*names: str) -> manifests.Render:
    return manifests.Render(
        docs=[{"kind": "Deployment", "metadata": {"name": name}} for name in names], large_configmaps=[]
    )


def test_wanted_only_with_open_inwoner_and_the_other_app():
    assert openinwoner.is_wanted(_render("openinwoner", "opennotificaties"), "opennotificaties")
    assert not openinwoner.is_wanted(_render("openinwoner"), "opennotificaties")
    assert not openinwoner.is_wanted(_render("opennotificaties"), "opennotificaties")


def test_is_subscribed_by_chart_only_with_the_zaken_webhook_job():
    job = {"kind": "Job", "metadata": {"name": f"{openinwoner.ZAKEN_WEBHOOK_JOB}0a1b2c3d"}}
    assert openinwoner.is_subscribed_by_chart(manifests.Render(docs=[job], large_configmaps=[]))
    assert not openinwoner.is_subscribed_by_chart(_render(openinwoner.ZAKEN_WEBHOOK_JOB))


def test_wiring_without_subscribe_only_selects_the_service(fake_run: FakeRun):
    openinwoner.wire_notifications(subscribe=False)
    assert fake_run.stdins == [openinwoner.NOTIFICATIONS_SERVICE]


def test_wiring_sends_the_script_and_secret_on_stdin(fake_run: FakeRun):
    openinwoner.wire_notifications(subscribe=True)
    (shell,) = fake_run.ran("kubectl", "exec", "-i", "deploy/openinwoner")
    assert openinwoner.SETTINGS["SECRET"] not in " ".join(shell)
    (script,) = fake_run.stdins
    assert script is not None
    assert script.startswith(openinwoner.NOTIFICATIONS_SERVICE)
    assert openinwoner.SETTINGS["SECRET"] in script
    assert script.endswith(openinwoner.SUBSCRIBE)


def test_link_gives_open_inwoner_the_token_of_open_formulieren_user(fake_run: FakeRun):
    openinwoner.link_open_formulieren()
    assert fake_run.ran("kubectl", "exec", "-i", "deploy/openformulieren", "-c", "openformulieren")
    assert fake_run.stdins == [openinwoner.FORMS_READER, openinwoner.FORMS_CLIENT]
    assert all(openinwoner.OPEN_FORMULIEREN_TOKEN in script for script in fake_run.stdins if script)
