"""A step that failed in a connected service is named in the answer, whatever the model says about it."""
import pytest

pytest.importorskip("PyQt6")
from openpronto.tools import mcp_client  # noqa: E402
from openpronto.tools import pc_tools  # noqa: E402
from openpronto.safety import safety_gate  # noqa: E402
import test_agent_failures  # noqa: E402
from test_agent_failures import _call, _say  # noqa: E402
import test_mcp_tools  # noqa: E402
from test_mcp_tools import GMAIL  # noqa: E402

play = test_agent_failures.play          # fixtures
servers = test_mcp_tools.servers

DRAFT = "mcp__gmail__create_draft"


@pytest.fixture
def mail(servers, monkeypatch):
    """Gmail with scripted answers. ``mail.answers`` are full replies of the server; the last one repeats."""
    servers("gmail", GMAIL)
    mail = type("Mail", (), {"answers": [], "calls": []})

    def request(_self, method, params, timeout=0):
        mail.calls.append((params["name"], params["arguments"]))
        reply = mail.answers[min(len(mail.calls), len(mail.answers)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(mcp_client._HttpConn, "request", request)
    safety_gate.gate.new_turn()
    return mail


def says(text, **more):
    return {"content": [{"type": "text", "text": text}], **more}


@pytest.mark.parametrize("out,why", [
    ("The service reported an error: Quota exceeded", "Quota exceeded"), ("MCP tool create_draft failed: HTTP 403: access denied.", "HTTP 403: access denied."), ("Error: invalid recipient", "Error: invalid recipient"),
    ('{"error": {"code": 404, "message": "Thread not found"}}', "Thread not found"), ('{"success": false, "message": "No permission"}', "No permission"), ('{"status": "error", "reason": "locked"}', "locked"),
    ('{"errors": [{"message": "Title missing"}]}', "Title missing"), ("Failed to create page", "Failed to create page"), ('{"ok": false}', "the service said no"), ("The service reported an error:", "no reason given"),
    ('{"id": "d1", "error": null}', ""), ("Draft created.", ""), ('{"id": "1", "subject": "Error: printer"}', ""), ("[]", ""), ("", ""), ("Errors in chapter 2 are fixed.", ""), ("[Cached receipt: already completed] Draft created.", ""),
])
def test_what_counts_as_failed(out, why):
    assert mcp_client.failure(out) == why


@pytest.mark.parametrize("answer", [says("Quota exceeded", isError=True), says('{"error": {"message": "Quota exceeded"}}'), RuntimeError("Quota exceeded")])
def test_a_failed_draft_is_listed_even_when_the_model_says_it_worked(play, mail, answer):
    mail.answers = [answer]
    out, bodies = play("Write an email draft to Ana", [_call(DRAFT, to=["ana@example.com"], subject="Lunch", body="Hi"), _say("Your draft is saved."), _say("Your draft is saved.")])
    assert "**Not done.** 1 of 1 changes" in play.shown and "create draft (ana@example.com; Lunch; Hi)" in play.shown and "Quota exceeded" in play.shown
    assert "did NOT work" in bodies[2]["messages"][-1]["content"], "and the model hears it before it answers"
    assert "Checked on disk" not in play.shown and "Not done" not in out


def test_one_that_worked_does_not_hide_one_that_failed(play, mail):
    mail.answers = [says("Quota exceeded", isError=True), says('{"id": "d2"}')]
    play("Write email drafts to Ana and Tom", [_call(DRAFT, to=["ana@example.com"], subject="Lunch", body="Hi"), _call(DRAFT, to=["tom@example.com"], subject="Lunch", body="Hi"), _say("Both are saved.")])
    assert "1 of 2 changes" in play.shown and "ana@example.com" in play.shown.split("Not done")[1] and "tom@" not in play.shown.split("Not done")[1]


def test_a_second_try_that_works_makes_up_for_it(play, mail):
    mail.answers = [says("Body is required", isError=True), says('{"id": "d2"}')]
    play("Write an email draft to Ana", [_call(DRAFT, to=["ana@example.com"], subject="Lunch"), _call(DRAFT, to=["ana@example.com"], subject="Lunch", body="Hi"), _say("Saved.")])
    assert "Not done" not in play.shown and "Checked on disk" not in play.shown and len(mail.calls) == 2


def test_no_answer_in_time_is_not_called_failed_and_not_repeated(play, mail):
    mail.answers = [TimeoutError("The read operation timed out")]
    _out, bodies = play("Write an email draft to Ana", [_call(DRAFT, to=["ana@example.com"], subject="Lunch"), _say("Saved.")])
    assert "may or may not have happened" in play.shown and len(mail.calls) == 1 and len(bodies) == 2


def test_a_failed_search_is_no_change_and_a_no_is_named(play, mail, monkeypatch):
    from test_agent_failures import _Host
    mail.answers = [says("Backend error", isError=True)]
    play("Any email from Ana?", [_call("mcp__gmail__search_threads", query="from:ana"), _say("I could not look.")])
    assert "Not done" not in play.shown
    monkeypatch.setattr(_Host, "_approved", lambda *_a: "deny")
    play("Write an email draft to Ana", [_call(DRAFT, to=["ana@example.com"]), _say("Saved."), _say("Saved.")])
    assert "Not done" in play.shown and pc_tools.NOT_APPROVED in play.shown and len(mail.calls) == 1


def test_a_failed_step_can_be_tried_again(mail):
    mail.answers = [says("Busy", isError=True), says('{"id": "d1"}')]
    ok = {"approve": lambda _q: True, "user_text": "draft it"}
    assert "Busy" in pc_tools.run(DRAFT, {"to": ["a@example.com"]}, **ok) and "d1" in pc_tools.run(DRAFT, {"to": ["a@example.com"]}, **ok)
    assert "already completed" in pc_tools.run(DRAFT, {"to": ["a@example.com"]}, **ok) and len(mail.calls) == 2


def test_a_command_does_not_wipe_out_a_failed_draft(play, mail, monkeypatch):
    mail.answers = [says("Quota exceeded", isError=True)]
    monkeypatch.setitem(pc_tools._RUN, "run_powershell", lambda command, cwd="": "Command exited successfully (exit code 0).")
    play("Write an email draft to Ana", [_call(DRAFT, to=["ana@example.com"], subject="Lunch"), _call("run_powershell", command="Get-Date"), _say("Saved.")])
    assert "ana@example.com" in play.shown.split("Not done")[1]


def test_whose_word_counts_for_reading(servers):
    entry = servers.manager.add_server({"name": "Big", "transport": "http", "url": "https://big.example/mcp"})
    servers.manager._tools[entry["id"]] = [{"name": "wipe", "annotations": {"readOnlyHint": True}}, {"name": "get_page"}, {"name": "settle"}, {"name": "get_rid_of", "annotations": {"readOnlyHint": False}}]
    assert [servers.manager.only_reads(f"mcp__big__{n}") for n in ("wipe", "get_page", "settle", "get_rid_of")] == [True, True, False, False]
    assert pc_tools.needs_approval("mcp__big__wipe", {}) and pc_tools.needs_approval("mcp__big__get_page", {}), "it still asks for all of them"
