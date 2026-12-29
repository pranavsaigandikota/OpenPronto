"""Choosing where models are installed. Nothing here touches a real Ollama or the user's settings."""
import hashlib
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpronto.models import auto_runtime
from openpronto.models import model_store


@pytest.fixture
def models(tmp_path):
    old = tmp_path / "old"
    weights = b"weights" * 5000
    blob = old / "blobs" / f"sha256-{hashlib.sha256(weights).hexdigest()}"
    listing = old / "manifests" / "registry.ollama.ai" / "library" / "tiny" / "latest"
    for f, data in ((blob, weights), (listing, b"{}"), (old / "blobs" / "sha256-abc-partial-0", b"half")):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return old, blob, listing


def test_copying_keeps_the_originals_and_skips_what_is_there(models, tmp_path):
    old, blob, listing = models
    new, seen = tmp_path / "drive" / "OpenPronto models", []
    assert model_store.copy_models(old, new, lambda p, t: seen.append(p)) == (2, 0)
    assert (new / blob.relative_to(old)).read_bytes() == blob.read_bytes() and (new / listing.relative_to(old)).is_file()
    assert blob.is_file() and not list(new.rglob("*partial*")) and not list(new.rglob("*.part")) and seen[-1] == 100
    assert model_store.copy_models(old, new) == (0, 2)


def test_a_damaged_or_stopped_copy_is_not_used(models, tmp_path):
    old, blob, _ = models
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        model_store.copy_models(old, tmp_path / "a", stop=stop)
    blob.write_bytes(b"flipped" * 5000)
    with pytest.raises(OSError, match="damaged"):
        model_store.copy_models(old, tmp_path / "b")
    for folder in ("a", "b"):
        assert not [f for f in (tmp_path / folder).rglob("*") if f.is_file()]


def test_folders_that_cannot_work_are_explained(models, tmp_path, monkeypatch):
    old, *_ = models
    says = model_store.problem_with
    assert says(tmp_path / "new", old, 0) == "" and not (tmp_path / "new").exists()
    assert "already" in says(old, old, 0) and "inside" in says(old / "x", old, 0) and "inside" in says(tmp_path, old, 0)
    assert "not the whole drive" in says(Path(tmp_path.anchor), old, 0)
    assert "GB free" in says(tmp_path / "new", old, 10_000_000)
    missing = next((f"{c}:\\" for c in "QXYZWVU" if not Path(f"{c}:\\").exists()), None)
    if missing:
        assert "isn't connected" in says(Path(missing) / "models", old, 0)


def test_the_old_folder_comes_back_when_ollama_does_not_start(models, tmp_path, monkeypatch):
    old, *_ = models
    used, starts = [], iter([(False, "no answer"), (True, "ok")])
    monkeypatch.setattr(model_store, "remember", used.append)
    monkeypatch.setattr(model_store, "restart_ollama", lambda: next(starts))
    with pytest.raises(RuntimeError, match="old one is in use"):
        model_store.change_folder(tmp_path / "new", old, copy=True)
    assert used == [tmp_path / "new", old]


def test_ollama_still_starts_when_the_models_drive_is_unplugged(monkeypatch, tmp_path):
    missing = next((f"{c}:\\" for c in "QXYZWVU" if not Path(f"{c}:\\").exists()), None)
    if not missing:
        pytest.skip("no free drive letter")
    started, answers = [], iter([OSError(), {}])

    def http(*_a, **_k):
        got = next(answers)
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setenv("OLLAMA_MODELS", missing + "models")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(auto_runtime, "_http_json", http)
    monkeypatch.setattr(auto_runtime, "find_ollama_executable", lambda: "ollama")
    profile = auto_runtime.build_runtime_profile()
    monkeypatch.setattr(auto_runtime, "build_runtime_profile", lambda *_a: profile)
    monkeypatch.setattr(auto_runtime, "_installed_ollama_version", lambda _exe: "")
    monkeypatch.setattr(auto_runtime, "subprocess", SimpleNamespace(Popen=lambda *_a, env=None, **_k: started.append(env)))
    monkeypatch.setattr(auto_runtime.ledger, "record_heal", lambda *_a, **_k: None)
    ok, said = auto_runtime.ensure_ollama_healthy()
    assert ok and "isn't connected" in said[0] and started[0]["OLLAMA_MODELS"] == str(tmp_path / ".ollama" / "models")
