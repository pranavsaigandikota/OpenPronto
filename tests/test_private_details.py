"""A skill that promises to hide private details keeps the promise in code, not only in its text."""
from __future__ import annotations

from pathlib import Path

import pytest
from openpronto.tools import skill_library as lib

SKILL = {"name": "bug-report", "slug": "bug-report", "body": "", "path": str(Path(__file__).resolve().parents[1] / "library" / "bug-report" / "SKILL.md")}


@pytest.fixture
def using():
    lib.begin(SKILL)
    yield
    lib.end()


@pytest.mark.parametrize("line, gone", [
    ("sync failed for user maria.lopez@example.com token=abc123secret", ("maria", "abc123secret")),
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abcdefghijk.xyz", ("eyJ", "xyz")),
    ('{"api_key": "k-99887766", "n": 3}', ("k-99887766",)),
    ("DB_PASSWORD=hunter2 retry", ("hunter2",)),
    (r'File "C:\Users\maria\app\sync.py", line 88', ("maria",)),
    ('File "/home/maria/app/sync.py", line 88', ("maria",)),
    ("postgres://admin:s3cretpw@db/app", ("s3cretpw",)),
    ("connect to 203.0.113.7 failed", ("203.0.113.7",)),
])
def test_private_details_are_replaced(using, line, gone):
    text = lib.without_private(line)
    assert "[removed]" in text and not any(g in text for g in gone)


@pytest.mark.parametrize("line", ["IndexError: list index out of range", 'File "sync.py", line 88, in push', "app version 2.3.1 on 127.0.0.1:8080", "2026-12-01 10:02:14 ERROR sync failed",
                                  "unexpected token at line 4", "secrets are read from the vault"])
def test_the_rest_of_a_log_stays(using, line):
    assert lib.without_private(line) == line


def test_twice_changes_nothing_more(using):
    once = lib.without_private("token=abc123secret for a@b.com")
    assert lib.without_private(once) == once


def test_only_while_such_a_skill_is_in_use():
    assert lib.without_private("a@b.com") == "a@b.com"


def test_a_named_skill_brings_the_tool_it_names(monkeypatch):
    from openpronto.tools import pc_tools

    names = lambda text: {t["function"]["name"] for t in pc_tools.extra_tools(text)}  # noqa: E731
    monkeypatch.setattr(pc_tools.skill_library, "asked_for", lambda text: {"body": "Look with git_changes."} if "pull-request-text" in text else None)
    assert "git_changes" in names("Use the pull-request-text skill on shop")
    assert "git_changes" not in names("What is on my desktop?")


@pytest.mark.parametrize("answer, typed, claims", [
    ("I've saved the cards in \"C:\\work\\lecture-cards.csv\". There are 5.", "Use the study-cards skill on lecture.txt", True),
    ("These cards are saved as lecture-cards.csv in the same folder.", "Use the study-cards skill on lecture.txt", True),
    ("I created a file called notes.txt for you.", "notes please", True),
    ("The report has been saved to report.docx.", "make it nice", True),
    ("I'll save these cards as cards.csv once you say yes.", "Use the study-cards skill", False),
    ("I saved it as notes.txt.", "where did you save it?", False),
    ("I moved to Berlin in the story, and the sea was grey.", "write a story", False),
    ("Python was created by Guido van Rossum.", "tell me about python", False),
])
def test_a_reported_change_is_noticed(answer, typed, claims):
    from openpronto.tools import pc_tools

    assert pc_tools.says_it_changed_files(answer, typed) is claims
