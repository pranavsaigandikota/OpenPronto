"""A setting for a model is kept only when it was measured to win on this PC."""
import pytest

from openpronto.models import fit, tune

SPILLED = lambda _m: {"gpu": 13.0, "size": 23.0}  # noqa: E731
MARK = lambda _m: {"Ollama": "1"}  # noqa: E731


@pytest.fixture(autouse=True)
def own_file(monkeypatch, tmp_path):
    monkeypatch.setattr(tune, "PATH", tmp_path / "tuned.json")


def speeds(table):
    seen = []

    def trial(_model, _ctx, extra):
        seen.append(extra.get("num_batch", 512))
        got = table[seen[-1]]
        if isinstance(got, Exception):
            raise got
        return got
    return trial, seen


def measure(table, placement=SPILLED, mark=MARK, **kw):
    trial, seen = speeds(table)
    return tune.tune("big:35b", 12288, trial=trial, placement=placement, mark=mark, **kw), seen


def test_the_faster_batch_is_kept_and_used_for_every_request():
    found, _ = measure({512: (400, 17), 1024: (1200, 16), 2048: (1275, 16), 4096: (1290, 16)})
    assert found["options"] == {"num_batch": 1024}          # 2048 is not clearly faster still
    assert fit.Fitter(tested=lambda _m: {}).apply({"model": "big:35b", "options": {"num_ctx": 9}})["options"] == {"num_ctx": 9, "num_batch": 1024}


@pytest.mark.parametrize("table", [{512: (400, 17), 1024: (450, 17), 2048: (460, 17), 4096: (470, 17)},      # hardly faster
                                   {512: (400, 17), 1024: (1200, 9), 2048: (1300, 9), 4096: (1400, 9)},      # writing suffers
                                   {512: (400, 17), 1024: OSError("out of memory"), 2048: (0, 0)}])
def test_nothing_is_changed_without_a_clear_win(table):
    found, _ = measure(table)
    assert found["options"] == {} and tune.options("big:35b") == {}


def test_a_model_on_the_card_is_left_alone():
    found, seen = measure({512: (3000, 90)}, placement=lambda _m: {"gpu": 8.0, "size": 8.0})
    assert found["options"] == {} and seen == [512]


def test_it_is_measured_once_until_something_changes():
    table = {512: (400, 17), 1024: (1200, 16), 2048: (1200, 16), 4096: (1200, 16)}
    measure(table)
    assert measure(table)[1] == []
    assert measure(table, mark=lambda _m: {"Ollama": "2"})[1][0] == 512


def test_stopping_keeps_nothing():
    found, _ = measure({512: (400, 17), 1024: (1200, 16)}, stopped=lambda: True)
    assert found is None and tune.load() == {}
    assert fit.fitter.options("big:35b") == {}
