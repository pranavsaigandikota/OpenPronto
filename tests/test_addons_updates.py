"""Add-ons and updates, without installing or downloading anything."""
import hashlib
from types import SimpleNamespace

import httpx
import pytest

from openpronto.safety import net_policy
from openpronto.system import addons, features, updates


@pytest.fixture(autouse=True)
def apart(tmp_path, monkeypatch):
    monkeypatch.setattr(features, "FEATURES_PATH", tmp_path / "features.json")
    monkeypatch.setattr(updates, "DATA_DIR", tmp_path)
    monkeypatch.setattr(net_policy, "refuse", lambda *a, **k: "")


def ran():
    calls = []
    return calls, lambda cmd, **_k: calls.append(cmd) or SimpleNamespace(returncode=0, stdout="", stderr="")


def test_adding_installs_only_the_listed_packages_and_remembers_it():
    calls, run = ran()
    addons.add("study", run=run)
    assert "pypdf>=5.0" in calls[0] and features.is_enabled("study")


def test_a_name_that_is_not_in_the_list_installs_nothing():
    calls, run = ran()
    with pytest.raises(addons.AddonError):
        addons.add("evil-package", run=run)
    assert calls == []


def test_removing_leaves_what_the_app_itself_needs(monkeypatch):
    monkeypatch.setattr(addons, "_has", lambda _r: True)
    monkeypatch.setattr(addons, "installed", lambda k: False)
    calls, run = ran()
    gone = addons.remove("media", run=run)
    assert gone == ["yt-dlp"] and "opencv-contrib-python" not in calls[0]


def release_client(tag, body=b"setup", digest=None, url=None):
    digest = digest or "sha256:" + hashlib.sha256(body).hexdigest()
    url = url or updates.DOWNLOADS + tag + "/OpenProntoSetup.exe"

    def answer(request):
        if "api.github.com" in request.url.host:
            return httpx.Response(200, json={"tag_name": tag, "assets": [{"name": updates.SETUP, "browser_download_url": url, "digest": digest}]})
        return httpx.Response(200, content=body)
    return httpx.Client(transport=httpx.MockTransport(answer))


def test_only_a_newer_version_is_an_update():
    assert updates.newest(release_client("v99.0.0"))["version"] == "99.0.0"
    assert updates.newest(release_client("v0.0.1")) is None


def test_a_setup_file_from_somewhere_else_is_left_alone():
    with pytest.raises(updates.UpdateError):
        updates.newest(release_client("v99.0.0", url="https://example.com/OpenProntoSetup.exe"))


def test_a_download_that_does_not_match_is_deleted(tmp_path):
    release = updates.newest(release_client("v99.0.0", digest="sha256:" + "0" * 64))
    with pytest.raises(updates.UpdateError):
        updates.download(release, release_client("v99.0.0"))
    assert not list((tmp_path / "update").iterdir())


def test_the_file_is_checked_again_before_it_runs():
    release = updates.newest(release_client("v99.0.0"))
    path = updates.download(release, release_client("v99.0.0"))
    started = []
    updates.install(path, release, start=lambda cmd, **_k: started.append(cmd))
    assert started[0][1] == "/SILENT"
    path.write_bytes(b"other")
    with pytest.raises(updates.UpdateError):
        updates.install(path, release, start=lambda *_a, **_k: started.append(1))
    assert len(started) == 1
