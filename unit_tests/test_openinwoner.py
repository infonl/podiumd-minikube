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


def test_wiring_sends_the_script_and_secret_on_stdin(fake_run: FakeRun):
    openinwoner.wire_notifications()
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
