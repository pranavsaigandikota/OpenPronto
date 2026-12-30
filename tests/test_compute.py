"""Processor only: whatever asks a model, and with whatever options, the graphics card stays free."""
from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path

import pytest

from openpronto.models import auto_runtime, compute, fit, hw_setup, tune

ROOT = Path(__file__).resolve().parents[1] / "openpronto"


@pytest.fixture
def cpu(monkeypatch):
    monkeypatch.setenv("PRONTO_COMPUTE", "cpu")
    monkeypatch.setattr(compute, "check_room", lambda _m: None)
    monkeypatch.setattr(tune, "load", dict)


def test_nothing_changes_while_the_card_may_be_used(monkeypatch):
    monkeypatch.setenv("PRONTO_COMPUTE", "auto")
    body = {"model": "m", "messages": [{}], "options": {"num_gpu": 20}, "keep_alive": -1}
    assert compute.final(body) is body


@pytest.mark.parametrize("options", [None, {}, {"num_gpu": 99}, {"num_gpu": -1, "main_gpu": 1, "num_ctx": 4096}])
@pytest.mark.parametrize("ask", [{"messages": [{"role": "user", "content": "hi"}]}, {"prompt": "hi"}, {"input": ["hi"]}, {"messages": []}])
def test_the_card_stays_free_whatever_the_caller_wants(cpu, options, ask):
    got = compute.final({"model": "m", "options": options, "keep_alive": -1, **ask})
    assert got["options"]["num_gpu"] == 0 and "main_gpu" not in got["options"]
    assert got["keep_alive"] == compute.WARM
    assert (options or {}).get("num_ctx") == got["options"].get("num_ctx")


def test_a_model_can_still_be_taken_out_of_memory(cpu):
    body = {"model": "m", "keep_alive": 0}
    assert compute.final(body) is body


def test_the_model_stays_loaded_between_answers(cpu, monkeypatch):
    from openpronto.media import openjutsu
    from openpronto.models.ollama_client import OllamaClient

    monkeypatch.setattr(openjutsu, "gpu_reserved", lambda: True)            # a video is being made: that path unloads after every answer
    client = OllamaClient()
    client.model = "m"
    body = client._payload([{"role": "user", "content": "hi"}], None, {"num_gpu": 40}, False, None)
    assert body["options"]["num_gpu"] == 0 and body["keep_alive"] not in (0, -1)
    asyncio.run(client.close())


def test_a_measured_setup_or_a_crash_does_not_bring_the_card_back(cpu):
    f = fit.Fitter(room=lambda _m: {"need": 1, "gpu": 99, "ram": 99}, placement=lambda _m: {}, record=lambda *_a: None, tested=lambda _m: {}, tuned=lambda _m: {"num_batch": 4096})
    f.pin("m", {"num_gpu": 33})
    assert f.options("m") == {"num_gpu": 0}
    f.pin("m", None)
    f.failed("m", "connection reset")
    assert f.options("m") == {"num_gpu": 0}


def test_the_pc_is_treated_like_one_without_a_card(cpu, monkeypatch):
    big = hw_setup.HardwareSpecs("RTX", 24.0, 64.0, "cpu", 16, True)
    monkeypatch.setattr(hw_setup, "_specs", (1e18, big))
    specs = hw_setup.detect_specs()
    assert specs.vram_gb == 0 and not specs.has_nvidia and hw_setup.is_weak_pc() and not hw_setup.gpu_voice_ok()
    assert auto_runtime.detect_free_vram_gb() == 0
    monkeypatch.setenv("PRONTO_COMPUTE", "auto")
    assert hw_setup.detect_specs() is big and hw_setup.gpu_voice_ok()


def test_a_model_that_does_not_fit_is_refused_and_a_smaller_one_is_named(monkeypatch):
    monkeypatch.setenv("PRONTO_COMPUTE", "cpu")
    monkeypatch.setattr(compute, "_checked", {})
    rows = [{"name": n, "size": g * 2**30} for n, g in (("big:70b", 40), ("small:3b", 2), ("mid:8b", 5), ("nomic-embed-text", 0.3))]
    monkeypatch.setattr(auto_runtime, "_http_json", lambda *_a, **_k: {"models": rows})
    monkeypatch.setattr(auto_runtime, "loaded_models_sync", lambda *_a, **_k: [])
    monkeypatch.setattr(auto_runtime, "detect_free_ram_gb", lambda: 8.0)
    with pytest.raises(compute.NotEnoughMemory, match="mid:8b is installed and would fit"):
        compute.final({"model": "big:70b", "messages": [{}]})
    compute.check_room("small:3b")
    monkeypatch.setattr(auto_runtime, "loaded_models_sync", lambda *_a, **_k: [{"name": "big:70b"}])
    compute.check_room("big:70b")                                           # it has its memory already


def test_video_work_says_why_it_can_not_run(cpu):
    from openpronto.media import local_video

    with pytest.raises(ValueError, match="needs the graphics card"):
        local_video.start("a story about a boat")


@pytest.mark.parametrize("speeds, threads", [({0: 10, 8: 14, 16: 11}, 8), ({0: 10, 8: 10.5, 16: 9}, None)])
def test_threads_are_kept_only_when_clearly_faster(monkeypatch, tmp_path, speeds, threads):
    monkeypatch.setattr(tune, "PATH", tmp_path / "tuned.json")
    monkeypatch.setattr(fit, "fingerprint", lambda _m: {})
    seen = []
    found = tune.compare_cpu("m", 4096, trial=lambda _m, _c, extra: seen.append(extra) or (speeds[extra.get("num_thread", 0)] * 10, speeds[extra.get("num_thread", 0)]), counts=[8, 16])
    assert all(e["num_gpu"] == 0 for e in seen)
    assert found["options"] == ({"num_thread": threads} if threads else {}) == tune.cpu_options("m")
    assert tune.options("m") == {} and tune.engine_env() == {}              # says nothing about the card


# Functions that talk to Ollama without the rule, each for a reason.
MAY = {("openpronto/models/auto_runtime.py", "_unload_model_sync"): "only unloads", ("openpronto/models/tune.py", "_trial"): "measures, on what its caller says",
       ("openpronto/models/setups.py", "ask"): "measures the card", ("openpronto/models/setups.py", "unload"): "only unloads",
       ("openpronto/media/local_video.py", "*"): "not started without the card", ("openpronto/media/openjutsu.py", "release_pronto_models"): "only unloads",
       ("openpronto/orchestrator/adapters.py", "unload"): "only unloads", ("openpronto/orchestrator/ledger_bridge.py", "stop"): "only unloads",
       ("openpronto/tools/pc_tools.py", "unload_model"): "goes through _ollama", ("openpronto/chat/work_loop.py", "*"): "goes through _ollama"}


def test_every_request_to_a_model_goes_through_the_rule():
    missed = []
    for file in ROOT.rglob("*.py"):
        text, name = file.read_text(encoding="utf-8"), file.relative_to(ROOT.parent).as_posix()
        if not re.search(r"/api/(?:chat|generate|embed)\b", text):
            continue
        for f in ast.walk(ast.parse(text)):
            if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            strings = [n.value for n in ast.walk(f) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not getattr(f.body[0], "value", None)]
            if not any(re.search(r"/api/(?:chat|generate|embed)$", s) for s in strings):
                continue
            part = ast.get_source_segment(text, f) or ""
            if not re.search(r"compute\.final\(|_final\(|_payload\(|_ollama\(", part) and (name, f.name) not in MAY and (name, "*") not in MAY:
                missed.append(f"{name}: {f.name}")
    assert not missed


def test_what_it_runs_on_comes_from_ollama(monkeypatch):
    rows = [{"name": "a:1b", "size": 100, "size_vram": 0}, {"name": "b:1b", "size": 100, "size_vram": 100}, {"name": "c:1b", "size": 100, "size_vram": 40}]
    monkeypatch.setattr(auto_runtime, "loaded_models_sync", lambda *_a, **_k: rows)
    assert [compute.where(m) for m in ("a:1b", "b:1b", "c:1b", "d:1b")] == ["Processor", "Graphics card", "Graphics card and processor (40% on the card)", "Not loaded yet"]


def test_the_choice_is_kept(tmp_path, monkeypatch):
    from openpronto import core

    monkeypatch.delenv("PRONTO_COMPUTE", raising=False)
    monkeypatch.setattr(core.SettingsStore, "path", tmp_path / "settings.json")
    store = core.SettingsStore()
    store.set("compute", "cpu")
    assert json.loads((tmp_path / "settings.json").read_text())["compute"] == "cpu" == core.SettingsStore().compute
