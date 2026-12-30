"""The setup that finishes this PC's own requests first is used, whatever the model is called."""
import json

import pytest

from openpronto.models import fit, setups, tune

PLAIN = {"name": "plain", "env": {}, "options": {}, "cost": [0.43, 1 / 1376, 1 / 85], "right": 8}
BATCH = {"name": "batch", "env": {}, "options": {"num_batch": 2048}, "cost": [0.59, 1 / 3026, 1 / 81], "right": 8}
BOTH = {"name": "both", "env": setups.CACHE, "options": {"num_batch": 4096}, "cost": [0.73, 1 / 2105, 1 / 134], "right": 8}


@pytest.fixture(autouse=True)
def own_files(monkeypatch, tmp_path):
    monkeypatch.setattr(tune, "PATH", tmp_path / "tuned.json")
    monkeypatch.setattr(setups, "PATH", tmp_path / "sizes.json")
    monkeypatch.setattr(tune, "_chosen", {})
    monkeypatch.setattr(setups, "cache_on", lambda: False)


def compare(tried=(PLAIN, BATCH, BOTH)):
    return tune.compare("Big:35b", 4096, measure=lambda *_a: list(tried), mark=lambda _m: {"Ollama": "1"})


def test_the_times_of_whole_requests_give_back_the_speeds():
    start, read, write = 0.7, 1 / 2000, 1 / 130
    rows = [(r, w, start + read * r + write * w) for r, w in setups.SIZES]
    assert setups.cost(rows) == pytest.approx([start, read, write])


@pytest.mark.parametrize("wanted, best", [([[8000, 20]] * 30, BATCH), ([[2000, 600]] * 30, BOTH), ([[20, 5]] * 30, PLAIN), ([], PLAIN)])
def test_the_winner_depends_on_how_the_model_is_used(wanted, best):
    assert setups.pick([PLAIN, BATCH, BOTH], wanted) is best


def test_only_sizes_are_kept_and_cached_text_does_not_count():
    for _ in range(300):
        fit.Fitter(tested=lambda _m: {}).finished("Big:35b", {"prompt_eval_count": 900, "prompt_eval_cached_count": 800, "eval_count": 40, "eval_duration": 10**9,
                                                              "message": {"content": "secret"}})
    kept = json.loads(setups.PATH.read_text(encoding="utf-8"))
    assert kept == {"big:35b": [[100, 40]] * setups.KEEP}
    assert setups.sizes("big:35b")[1] and not setups.sizes("other")[1]


def test_a_measurement_is_not_counted_as_use():
    f = fit.Fitter(tested=lambda _m: {})
    f.pin("m", {})
    f.finished("m", {"prompt_eval_count": 900, "eval_count": 40, "eval_duration": 10**9})
    assert not setups.PATH.exists()


def test_a_running_ollama_gets_only_what_it_can_do(monkeypatch):
    monkeypatch.setattr("openpronto.models.auto_runtime._unload_model_sync", lambda *_a: True)
    setups.PATH.write_text(json.dumps({"big:35b": [[6000, 300]] * 30}), encoding="utf-8")
    found = compare()
    assert found["real"] and found["env"] == setups.CACHE and "less time" in found["why"]
    assert tune.options("big:35b") == {"num_batch": 2048}           # the cache is off here
    assert tune.engine_env() == setups.CACHE                        # for the next time Pronto starts Ollama
    monkeypatch.setattr(setups, "cache_on", lambda: True)
    assert tune.options("big:35b") == {"num_batch": 4096}


def test_a_dense_model_is_left_without_an_expert_cache(monkeypatch):
    tried = []

    class Fake:
        def __init__(self, env): self.env = env
        def __enter__(self): return self
        def __exit__(self, *_a): pass
        def unload(self, _m): pass

    def trial(engine, _model, options):
        tried.append((bool(engine.env), options.get("num_batch", 0)))
        if options.get("num_batch") == 4096 and not engine.env:
            raise OSError("out of memory")
        return {"cost": [1, 1, 1], "right": 5 if engine.env and options.get("num_batch") == 2048 else 8}
    dense = setups.measure("m", 4096, engine=Fake, trial=trial, has_experts=lambda _m: 0)
    assert tried == [(False, 0), (False, 2048), (False, 4096)] and len(dense) == 2
    tried.clear()
    mixture = setups.measure("m", 4096, engine=Fake, trial=trial, has_experts=lambda _m: 256)
    assert [bool(s["env"]) for s in mixture] == [False, False, True, True]      # the one with worse answers is dropped
    assert setups.measure("m", 4096, stopped=lambda: True, engine=Fake, trial=trial, has_experts=lambda _m: 256) is None


def test_nothing_measured_changes_nothing(monkeypatch):
    monkeypatch.setattr("openpronto.models.auto_runtime._unload_model_sync", lambda *_a: True)
    assert tune.options("new") == {} and tune.engine_env() == {}
    assert tune.compare("new", 4096, measure=lambda *_a: None, mark=lambda _m: {}) is None and tune.load() == {}
