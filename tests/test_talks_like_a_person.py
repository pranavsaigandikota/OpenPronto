"""Jokes get a joke back, a bad day doesn't, and a small model's form letter is asked for again."""
from __future__ import annotations

from openpronto.chat import chat_context as c
import pytest


@pytest.mark.parametrize("text", [
    "Sorry, I can't assist with that request as the user does not specify the task or actions to be taken. However, I am here to help with any questions or tasks you may have.",
    "Sorry, but I can\u2019t assist with that request as the user does not specify the task.",
    "Sorry, I am a text-based AI and do not have any power or authority to make decisions or commands. I am here to assist with any questions or tasks you may have.",
])
def test_form_letters_are_recognised(text):
    assert c.is_stiff(text)


@pytest.mark.parametrize("text", [
    "I can't help with that. Breaking into someone's account is illegal, but I can show you how to protect yours.",
    "Chair. She has work to do.",
    "I don't have days, I'm an AI, but this chat is going well.",
    "The user didn't get an email because the address is wrong.",
    "I can't open that file: it is locked by Excel.",
])
def test_real_answers_and_real_refusals_stay(text):
    assert not c.is_stiff(text)


@pytest.mark.parametrize("text", ["my boss yelled at me in front of everyone today", "ok but for real, my dog ate chocolate an hour ago", "my grandma died", "i\u2019m so sad",
                                  "I got fired", "i had a horrible day", "he broke up with me"])
def test_serious_messages(text):
    assert c.is_serious(text)


@pytest.mark.parametrize("text", ["i am officially a potato now", "who is the boss, me or yashvi?", "chair or bed", "my printer is plotting against me", "any good movie for tonight?",
                                  "rename the photos by date", "lol", "is my cat the ceo now"])
def test_jokes_and_small_talk_are_not(text):
    assert not c.is_serious(text)


def test_an_agent_without_a_chosen_model_uses_the_main_one(monkeypatch):
    from openpronto.ui import workspace_ui as ui

    monkeypatch.setattr(ui.pc_tools, "chat_model", lambda: "big:8b")
    monkeypatch.setattr(ui, "list_chat_models", lambda: ["tiny:0.5b", "big:8b"])
    follow = lambda bot: ui.WorkspaceWindow._follow_main_model(ui.WorkspaceWindow, {"kind": "persona", "id": "b1", "name": "funbot", **bot})  # noqa: E731
    assert follow({"model": "tiny:0.5b"})["model"] == "big:8b"
    assert follow({"model": "tiny:0.5b", "model_picked": True})["model"] == "tiny:0.5b"
    assert follow({"model": "tiny:0.5b", "id": ui.CODER_ID})["model"] == "tiny:0.5b"
    assert "helpful assistant" not in follow({"model": "tiny:0.5b", "instructions": "You are funbot, a helpful assistant."})["instructions"]
    assert follow({"model": "tiny:0.5b", "instructions": "You only speak in rhymes."})["instructions"] == "You only speak in rhymes."
    monkeypatch.setattr(ui, "list_chat_models", lambda: ["tiny:0.5b"])
    assert follow({"model": "tiny:0.5b"})["model"] == "tiny:0.5b"
