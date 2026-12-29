"""Long chats and long texts: what leaves the model's window is still found, and odd input breaks nothing."""
import asyncio
import json
import threading
import zlib

import numpy as np
import pytest

from openpronto.chat import recall
from openpronto.memory import library


def user(text):
    return {"role": "user", "content": text}


def reply(text):
    return {"role": "assistant", "content": text}


PAD = [m for i in range(60) for m in (user(f"Tell me something about topic {i} and its colours"), reply(f"Topic {i} has many colours, most of them quiet. " * 6))]


@pytest.fixture(autouse=True)
def words_as_vectors(monkeypatch, tmp_path):
    """A stand-in for the embedding model: texts that share words are near each other."""
    def embed(texts):
        out = np.zeros((len(texts), 256), np.float32)
        for row, text in zip(out, texts):
            for w in recall.words(text.removeprefix("search_query: ").removeprefix("search_document: ")):
                row[zlib.crc32(w.encode()) % 256] += 1
            row /= np.linalg.norm(row) or 1
        return out
    monkeypatch.setattr(library, "embed", embed)
    monkeypatch.setattr(recall, "DATA_DIR", tmp_path)
    monkeypatch.setattr(recall, "_db", None)


def find(said, asked, room=500):
    return recall.earlier([*PAD, user(said), reply("ok"), *PAD], asked, room)[0]


def notes(history, old, *replies, conv=None):
    conv, left = {"messages": history} if conv is None else conv, iter(replies)

    async def chat(_messages, options=None, fmt=None):
        return {"content": next(left, "{}")}
    asyncio.run(recall.condense(conv, history, old, chat))
    return conv


def answer(**slots):
    return json.dumps({"goal": [], "decisions": [], "facts": [], "open": [], "outdated": []} | slots)


# ------------------------------------------------------------------ the chat
def test_the_window_keeps_its_size_and_its_cut():
    cuts = []
    for n in range(2, len(PAD) + 1, 2):
        old, new = recall.window(PAD[:n], 3000)
        assert old + new == PAD[:n] and sum(recall._tokens(m["content"]) for m in new) <= 3900
        assert new[0]["role"] == "user"
        cuts.append(len(old))
    assert cuts == sorted(cuts) and len(set(cuts)) < 9          # each move of the cut makes the model read the chat again


def test_an_old_fact_is_found_and_small_talk_brings_nothing():
    assert "8471" in find("The staging server heron answers on port 8471.", "Which port has heron?")
    assert "सत्रह" in find("मेरी बहन की शादी सत्रह मार्च को है।", "मेरी बहन की शादी कब है?")
    for said in ("Thanks, that helps!", "", "why " * 25_000):
        assert isinstance(find("The logo is teal.", said), str)
    assert find("The logo is teal.", "Write a poem about snow") == ""


def test_it_means_what_was_said_just_before():
    old = [*PAD, user("I fly to Porto at 6:35."), reply("ok"), *PAD]
    assert "6:35" in recall.earlier(old, "And at what time did it leave before the change?", 500, "Your flight to Porto leaves at 11:20.")[0]


def test_a_fact_that_changed_comes_in_order():
    got = recall.earlier([*PAD, user("Our server is called heron."), reply("ok"), *PAD, user("The server is now called osprey."), reply("ok"), *PAD], "What is our server called?", 600)[0]
    assert 0 <= got.index("heron") < got.index("osprey")


def test_a_password_is_neither_found_nor_noted():
    assert "hunter2" not in find("my netflix password is hunter2!x9", "what is my netflix password?")
    assert "hunter2" not in recall._line(user("my netflix password is hunter2!x9"))


def test_messages_without_text_and_without_users():
    assert isinstance(recall.earlier([{"role": "user", "content": None}, {"role": "assistant"}, *PAD], "colours of topic 7", 300)[0], str)
    assert recall.window([], 500) == ([], []) and recall.earlier([], "x", 500) == ("", [])
    assert sum(map(len, recall.window([reply("x " * 500)] * 30, 300))) == 30


# ------------------------------------------------------------------ the notes
TALK = [user("We use Postgres 16 for Kestrel."), reply("ok"), user("bye"), reply("bye")]


def test_an_invented_note_is_refused():
    conv = notes(TALK, TALK[:2], answer(facts=["The user uses Postgres 16.", "The user lives in Vienna."]))
    assert [n["text"] for n in conv["recall"]["notes"]] == ["The user uses Postgres 16."]


@pytest.mark.parametrize("broken", ["", "not json", "[]", "null", "5", '{"facts": "text"}', '{"facts": [null, 5, {"a": 1}], "outdated": ["x", null, 99]}'])
def test_a_broken_answer_makes_no_notes(broken):
    assert notes(TALK, TALK[:2], broken)["recall"]["notes"] == []


def test_a_question_that_was_answered_is_no_note():
    talk = [user("Give me a fact about noise number 12. My sister Ines is allergic to walnuts."), reply("ok"), *TALK]
    conv = notes(talk, talk[:2], answer(open=["The user wants a fact about noise number 12."], about_user=["3. The user's sister Ines is allergic to walnuts."]))
    assert [n["text"] for n in conv["recall"]["notes"]] == ["The user's sister Ines is allergic to walnuts."]


def test_notes_that_differ_only_in_a_number_go_first():
    history = [user("The flight to Porto leaves at 6:35."), reply("ok")] + [m for i in range(80) for m in (user(f"Case {i} is common. " * 60), reply("ok"))]
    conv = {"messages": history}

    async def chat(messages, options=None, fmt=None):
        part = messages[0]["content"].split("NEXT PART OF THE CHAT:")[1]
        return {"content": answer(facts=[f"Case {i} is common." for i in range(80) if f"Case {i} is" in part] + ["The flight to Porto leaves at 6:35."] * ("Porto" in part))}
    asyncio.run(recall.condense(conv, history, history[:-4], chat))
    texts = [n["text"] for n in conv["recall"]["notes"]]
    assert "The flight to Porto leaves at 6:35." in texts and len(texts) == 22


def test_a_note_leaves_only_for_a_newer_one():
    talk = [user("We decided against Redis."), reply("ok"), user("The flight to Porto leaves at 6:35."), reply("ok"), user("They moved it, it now leaves at 11:20."), reply("ok"), *TALK]
    conv = notes(talk, talk[:4], answer(decisions=["The user decided against Redis."], facts=["The flight to Porto leaves at 6:35."]))
    conv = notes(talk, talk[:6], answer(facts=["The flight to Porto leaves at 11:20."], outdated=[1, 2]), conv=conv)
    assert [n["text"] for n in conv["recall"]["notes"]] == ["The user decided against Redis.", "The flight to Porto leaves at 11:20."]


def test_an_edit_anywhere_starts_the_notes_again():
    conv = notes(TALK, TALK[:2], answer(facts=["The user uses Postgres 16."]))
    assert recall.noted(conv, TALK) == 2
    assert recall.noted(conv, [user("something else"), *TALK[1:]]) == 0 and "recall" not in conv


def test_a_goal_survives_hundreds_of_facts():
    history = [m for i in range(80) for m in (user(f"I am planning a move. Fact number {i} is Alpha{i}. " * 12), reply("ok"))]
    conv = {"messages": history}

    async def chat(messages, options=None, fmt=None):
        import re
        new = dict.fromkeys(re.findall(r"Alpha\d+", messages[0]["content"].split("NEXT PART OF THE CHAT:")[1]))
        return {"content": answer(facts=[f"A name is {n}." for n in new], goal=["The user is planning a move."])}
    asyncio.run(recall.condense(conv, history, history[:-4], chat))
    texts = [n["text"] for n in conv["recall"]["notes"]]
    assert len(texts) <= 23 and {"The user is planning a move.", "A name is Alpha77."} <= set(texts)
    assert "What the user wants to reach" in recall.notes_text(conv)


# ------------------------------------------------------------------ long texts
def test_a_long_text_keeps_beginning_end_contents_and_what_was_asked():
    text = "# Lease\n" + "".join(f"\n## Part {i}\n" + f"Nothing special stands in part {i}. " * 30 for i in range(80)) + "\n\nThe deposit is 2,350 euros.\n\n" + "More words. " * 3000 + "\n\nSigned in Graz."
    got = recall.fit(text, "How much is the deposit?", 2500)
    assert recall._tokens(got) < 2700 and got.startswith("[Contents]")
    assert "2,350" in got and "# Lease" in got and "Signed in Graz." in got


@pytest.mark.parametrize("text, asked, there", [
    ("abcdefghij" * 50_000 + " SECRET77 " + "klmnop" * 1000, "where is SECRET77", "SECRET77"),
    ("今日はとても良い天気ですね。散歩に行きましょう。" * 400 + "会議室の暗証番号は4711です。" + "夕食はカレーです。" * 400, "会議室の暗証番号は？", "4711"),
    ("\U0001f642\x00\ud83d a\n" * 9000, "smile", ""), ("a b c\n" * 5000, "", "a b c"), ("", "x", "")],
                         ids=["one line", "Japanese", "half characters", "no question", "empty"])
def test_odd_texts(text, asked, there):
    got = recall.fit(text, asked, 3000)
    assert there in got and recall._tokens(got) < 3300


# ------------------------------------------------------------------ the search file
def test_a_damaged_search_file_starts_again(tmp_path):
    (tmp_path / "recall.db").write_bytes(b"rubbish" * 500)
    assert "teal" in find("The logo is teal.", "which colour has the logo")


def test_no_embedding_model(monkeypatch):
    monkeypatch.setattr(library, "embed", lambda _t: None)
    assert "8471" in find("The port is 8471 on heron.", "heron port")


def test_several_chats_while_one_is_deleted():
    errors = []

    def go(i):
        try:
            for k in range(3):
                find(f"Box {i} holds item{i}{k}", f"what is in box {i}")
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    recall.forget()
    for t in threads:
        t.join()
    assert not errors
