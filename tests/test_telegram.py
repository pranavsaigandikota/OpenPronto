"""The phone link through Telegram, against a Telegram of our own on this PC."""
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openpronto.phone import telegram_gateway as telegram
from openpronto.safety import file_guard, net_policy, vault

TOKEN = "123456789:" + "A" * 35
ME, STRANGER = 777, 666


class FakeTelegram:
    def __init__(self):
        self.updates, self.sent, self.calls, self.n = [], [], [], 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                method = self.path.rsplit("/", 1)[1]
                outer.calls.append((method, body))
                if TOKEN not in self.path:
                    return self.say(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                result = True
                if method == "getMe":
                    result = {"username": "my_pronto_bot"}
                elif method == "getUpdates":
                    end = time.monotonic() + 0.2
                    while not [u for u in outer.updates if u["update_id"] >= body["offset"]] and time.monotonic() < end:
                        time.sleep(0.01)
                    result = [u for u in outer.updates if u["update_id"] >= body["offset"]]
                elif method == "sendMessage":
                    outer.sent.append(body)
                    result = {"message_id": len(outer.sent)}
                self.say(200, {"ok": True, "result": result})

            def say(self, code, data):
                raw = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _add(self, **what):
        self.n += 1
        self.updates.append({"update_id": self.n, **what})

    def write(self, text, uid=ME, chat=None, age=0, **more):
        self._add(message={"from": {"id": uid, "first_name": "Ada"}, "chat": chat or {"id": uid, "type": "private"}, "text": text, "date": time.time() - age, **more})

    def press(self, data, uid=ME):
        self._add(callback_query={"id": "1", "from": {"id": uid}, "data": data})

    def until(self, test, seconds=5.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.01)
        return False

    def said(self, words):
        return self.until(lambda: any(words in m["text"] for m in self.sent))


@pytest.fixture
def phone(monkeypatch, tmp_path):
    fake = FakeTelegram()
    monkeypatch.setattr(telegram, "API", f"http://127.0.0.1:{fake.server.server_port}")
    monkeypatch.setattr(telegram, "FILE", tmp_path / "telegram.json")
    monkeypatch.setattr(vault, "_seal", lambda t: t[::-1])
    monkeypatch.setattr(vault, "_open", lambda t: t[::-1])
    monkeypatch.setattr(net_policy, "_current", net_policy.NetworkPolicy())
    monkeypatch.setattr(net_policy, "_loaded", True)
    asked, fake.answer = [], lambda text, images, history, approve, stopped: f"You wrote: {text}"

    def answer(*a):
        asked.append(a)
        return fake.answer(*a)

    fake.asked, fake.link = asked, telegram.Link(answer)
    yield fake
    fake.link.stop()
    fake.server.shutdown()


def linked(phone):
    code = phone.link.connect(TOKEN)
    phone.write(code.lower())
    assert phone.said("Linked.")
    return phone


def test_a_phone_is_linked_with_the_code_and_gets_answers(phone):
    linked(phone)
    phone.write("hello")
    assert phone.said("You wrote: hello") and phone.link.user_id == ME and not phone.link.code
    assert all(m["chat_id"] == ME for m in phone.sent)


def test_strangers_and_groups_are_ignored(phone):
    linked(phone)
    phone.write("delete everything", uid=STRANGER)
    phone.write("/unlink", uid=STRANGER)
    phone.write("hello", chat={"id": -100, "type": "group"})
    phone.write("mine")
    assert phone.said("You wrote: mine")
    assert len(phone.asked) == 1 and phone.link.user_id == ME and all(m["chat_id"] == ME for m in phone.sent)


def test_guessing_the_code_ends_it(phone):
    phone.link.connect(TOKEN)
    for _ in range(telegram.CODE_TRIES):
        phone.write("AAAAAAAA", uid=STRANGER)
    assert phone.until(lambda: phone.link.problem)
    assert not phone.link.code and not phone.link.user_id and not phone.sent


def test_a_code_works_once_and_not_for_ever(phone, monkeypatch):
    code = phone.link.connect(TOKEN)
    phone.write(code)
    assert phone.said("Linked.")
    phone.write(code, uid=STRANGER)
    phone.write("still me")
    assert phone.said("still me") and phone.link.user_id == ME
    monkeypatch.setattr(telegram, "CODE_LASTS", -1)
    phone.link.new_code()
    assert phone.link.code == ""


@pytest.mark.parametrize("press, said", [("y", "once"), ("n", "deny")])
def test_a_file_change_is_asked_on_the_phone(phone, press, said):
    got = []
    phone.answer = lambda t, i, h, approve, s: got.append(approve("Pronto", file_guard.Ask("Create C:\\Notes\\a.txt", "change"))) or "done"
    linked(phone).write("make a note")
    assert phone.said("May I do this?")
    key = phone.sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"][1:]
    phone.press("y" + key, uid=STRANGER)
    phone.press("ywrong")
    phone.press(press + key)
    assert phone.said("done") and got == [said]


@pytest.mark.parametrize("ask", [file_guard.Ask("Run this command:\nformat D:", "command"), file_guard.Ask("Delete this", "delete"), "Send this mail to Bob", file_guard.Ask("x" * 5000, "change")])
def test_risky_or_long_steps_need_the_pc(phone, ask):
    got = []
    phone.answer = lambda t, i, h, approve, s: got.append(approve("Pronto", ask)) or "done"
    linked(phone).write("go")
    assert phone.said("done") and got == ["deny"] and not any(m.get("reply_markup") for m in phone.sent)


def test_nobody_answering_is_a_no(phone, monkeypatch):
    monkeypatch.setattr(telegram, "ANSWER_WITHIN", 0.2)
    got = []
    phone.answer = lambda t, i, h, approve, s: got.append(approve("Pronto", file_guard.Ask("Create a.txt", "change"))) or "done"
    linked(phone).write("go")
    assert phone.said("done") and got == ["deny"]


def test_old_and_forwarded_messages_are_not_carried_out(phone):
    linked(phone)
    phone.write("delete my notes", age=3600)
    phone.write("delete my notes", forward_origin={"type": "user"})
    assert phone.said("was not running") and phone.said("forwarded") and not phone.asked


def test_stop_ends_the_job_and_its_question(phone):
    got = []
    phone.answer = lambda t, i, h, approve, stopped: got.append((approve("Pronto", file_guard.Ask("Create a.txt", "change")), stopped())) or "done"
    linked(phone).write("go")
    assert phone.said("May I do this?")
    phone.write("/stop")
    assert phone.until(lambda: got) and got == [("deny", True)]


def test_unlinking_deletes_the_token(phone):
    linked(phone).write("/unlink")
    assert phone.until(lambda: not telegram.FILE.exists()) and not phone.link.running


def test_offline_and_a_managed_pc_stop_it(phone, monkeypatch):
    linked(phone)
    monkeypatch.setattr(net_policy, "_current", net_policy.NetworkPolicy(offline=True, reason="Offline mode is on."))
    assert phone.until(lambda: not phone.link.running)
    assert not phone.link.start()
    monkeypatch.setattr(net_policy, "_current", net_policy.NetworkPolicy(pc_only=True, pc_only_managed=True))
    assert not phone.link.start()


def test_the_token_is_never_in_a_log_an_error_or_the_file(phone, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    linked(phone).write("hi")
    assert phone.said("You wrote: hi")
    assert TOKEN not in telegram.FILE.read_text(encoding="utf-8")
    bot = telegram.Bot(TOKEN)
    monkeypatch.setattr(telegram, "API", "http://127.0.0.1:9")
    with pytest.raises(telegram.TelegramError) as e:
        bot.call("getMe")
    assert TOKEN not in str(e.value) and e.value.__cause__ is None
    assert not [r for r in caplog.records if TOKEN in r.getMessage() and not r.name.startswith("httpcore")]


def test_a_wrong_token_is_said(phone):
    with pytest.raises(telegram.TelegramError, match="BotFather"):
        phone.link.connect("hello")
    with pytest.raises(telegram.TelegramError, match="doesn't know"):
        phone.link.connect("987654321:" + "B" * 35)
    assert not telegram.FILE.exists()


def test_long_answers_are_split_and_marks_removed():
    parts = telegram.pieces("line of text\n" * 900)
    assert len(parts) > 2 and all(len(p) <= telegram.MOST_TEXT for p in parts) and sum(p.count("line") for p in parts) == 900
    assert telegram.plain("## Head\n- **a**\n[site](https://x.example)") == "Head\n\u2022 a\nsite: https://x.example"
