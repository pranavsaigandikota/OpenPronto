"""When the clock is told to the model."""
from datetime import datetime

from openpronto.chat.chat_context import the_time

NIGHT = datetime(2026, 12, 29, 22, 0)


def test_a_question_that_depends_on_the_hour_gets_it():
    for text in ("What's left to do today?", "remind me in 20 minutes", "I can't, what's on later", "what time is it"):
        assert the_time(text, NIGHT) == "(It is 22:00 now.)", text


def test_text_handed_over_to_be_reworded_does_not():
    for text in ("Rewrite this politely: You sent the wrong invoice. Fix it today.",
                 "Make this nicer: 'You sent the wrong invoice again. Fix it today.'",
                 'What does "see you tonight, do not be late" mean in Spanish?',
                 "could you translate the meeting is today into French"):
        assert the_time(text, NIGHT) == "", text
