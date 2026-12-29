"""Give every test run its own data folder, so tests never read or change the user's chats, settings or logs."""
import os
import tempfile

_data = tempfile.TemporaryDirectory(prefix="pronto-tests-", ignore_cleanup_errors=True)
os.environ["JARVIS_DATA_DIR"] = _data.name
# The welcome popup opens by itself shortly after the window. On a slow machine that was in the middle of a test, which
# then waited forever for a click. Tests that want the popup open it themselves.
os.environ["PRONTO_NO_SETUP_POPUP"] = "1"
# No test talks to the Ollama on this PC: some of them unload models, which would interrupt whoever is using one.
for _name in ("PRONTO_OLLAMA_HOST", "BUDDY_OLLAMA_HOST", "JARVIS_OLLAMA_HOST"):
    os.environ[_name] = "http://127.0.0.1:9"

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def every_name_is_on_the_internet(monkeypatch):
    """No test asks a real name server. A test about names that lead home sets its own answer."""
    import net_policy

    monkeypatch.setattr(net_policy, "_lookup", lambda _host: ["93.184.216.34"])
