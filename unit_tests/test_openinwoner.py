"""podiumd_minikube.openinwoner: Open Inwoner's abonnement on kanaal zaken."""

from conftest import FakeRun

from podiumd_minikube import manifests
from podiumd_minikube import openinwoner


def _render(*names: str) -> manifests.Render:
    return manifests.Render(
        docs=[{"kind": "Deployment", "metadata": {"name": name}} for name in names], large_configmaps=[]
    )


def test_wanted_only_with_open_inwoner_and_open_notificaties():
    assert openinwoner.is_wanted(_render("openinwoner", "opennotificaties"))
    assert not openinwoner.is_wanted(_render("openinwoner"))
    assert not openinwoner.is_wanted(_render("opennotificaties"))


def test_wiring_sends_the_script_and_secret_on_stdin(fake_run: FakeRun):
    openinwoner.wire_notifications()
    (shell,) = fake_run.ran("kubectl", "exec", "-i", "deploy/openinwoner")
    assert openinwoner.SETTINGS["SECRET"] not in " ".join(shell)
    (script,) = fake_run.stdins
    assert script is not None
    assert openinwoner.SETTINGS["SECRET"] in script
    assert script.startswith(openinwoner.NOTIFICATIONS_SERVICE)
    assert script.endswith(openinwoner.SUBSCRIBE)
