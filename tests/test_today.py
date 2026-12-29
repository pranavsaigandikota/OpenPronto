"""The date and the time in what the model reads."""
from datetime import datetime

import pytest

from openpronto.chat import chat_context

NOW = datetime(2026, 12, 29, 16, 52)


def test_the_date_is_written_out():
    assert chat_context.today(NOW) == "Today is Tuesday, 29 December 2026 (2026-12-29)."


@pytest.mark.parametrize("text, wanted", [("What is my next meeting?", True), ("What's left today?", True), ("Remind me in two hours", True), ("Tidy my Downloads folder", False), ("", False)])
def test_the_time_only_where_it_matters(text, wanted):
    assert chat_context.the_time(text, NOW) == ("(It is 16:52 now.)" if wanted else "")
