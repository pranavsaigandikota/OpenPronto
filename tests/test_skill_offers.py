"""Offering a library skill that is not added yet. No model and no network."""
from openpronto.tools import skill_library, skills

ENTRY = {"name": "meeting-actions", "description": "Turns meeting notes into actions.", "files": []}


def ready(monkeypatch, state=""):
    monkeypatch.setattr(skill_library.library, "entries", [ENTRY])
    monkeypatch.setattr(skill_library.library, "refused", lambda: "")
    monkeypatch.setattr(skill_library.library, "state", lambda _e: state)
    monkeypatch.setattr(skill_library, "taken", lambda _n: "")
    monkeypatch.setattr(skills, "fitting", lambda _t, most=3, closer=0, among=None: among or [])
    monkeypatch.setattr(skill_library, "_pick", lambda offers, *_a: offers[0] if offers else None)
    skill_library._offered.clear()


def test_a_skill_is_offered_once(monkeypatch):
    ready(monkeypatch)
    assert skill_library.suggest("sort out my meeting notes", "m", 4096) == ENTRY
    assert skill_library.suggest("sort out my meeting notes", "m", 4096) is None


def test_one_that_is_added_already_is_not_offered(monkeypatch):
    ready(monkeypatch, state="added")
    assert skill_library.suggest("sort out my meeting notes", "m", 4096) is None


def test_offline_nothing_is_offered(monkeypatch):
    ready(monkeypatch)
    monkeypatch.setattr(skill_library.library, "refused", lambda: "offline")
    assert skill_library.suggest("sort out my meeting notes", "m", 4096) is None
