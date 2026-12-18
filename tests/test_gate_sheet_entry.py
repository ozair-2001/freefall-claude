"""Filling in a spreadsheet the user asked for runs without asking (fork):
typed rows with Tab and line breaks, Return, Tab and paste, in Excel or
Numbers, or in a browser when the request names a sheet."""

import asyncio

import pytest

from freefall.commands import LineParser
from freefall.decide.local import LocalDecider
from freefall.safety.gate import SafetyGate

CHROME = "com.google.chrome"
TASK = "Task: ask Claude for a list of 10 restaurants in Lahore and export the list to a Google sheet"


def verdict(line, app=CHROME, task=TASK):
    p = LineParser()
    (cmd,) = p.feed(line + "\n") + p.flush()
    g = SafetyGate(LocalDecider(), platform="macos")
    return asyncio.run(g.assess(cmd, None, task, app=app))


@pytest.mark.parametrize(
    "line",
    ['type "Name\\tArea\\nKababjees\\tGulberg\\n"', "press return", "press tab", "press shift+tab", "press cmd+v"],
)
def test_rows_go_into_a_google_sheet_without_asking(line):
    assert verdict(line).action == "allow"


def test_numbers_and_excel_need_no_sheet_word():
    assert verdict('type "a\\tb\\n"', app="com.apple.iwork.numbers", task="Task: make a table").action == "allow"
    assert verdict("press return", app="com.microsoft.excel", task="Task: fill in the totals").action == "allow"


def test_urdu_sheet_word_counts():
    assert verdict('type "a\\tb\\n"', task="Task: یہ لسٹ گوگل شیٹ میں ڈال دو").action == "allow"


@pytest.mark.parametrize(
    "task",
    [
        "Task: put the list in a Google sheet and share it with Bilal",
        "Task: delete the old rows in the sheet",
        "Task: put my passwords in a sheet",
    ],
)
def test_sends_deletes_and_credentials_still_ask(task):
    assert verdict('type "a\\tb\\n"', task=task).action == "confirm"


def test_without_a_sheet_in_the_request_a_browser_still_asks():
    assert verdict('type "hi\\nthere\\n"', task="Task: write to Sara on WhatsApp").action == "confirm"


def test_typed_password_text_still_asks():
    assert verdict('type "password\\thunter2\\n"').action == "confirm"


def test_other_shortcuts_are_not_covered():
    assert verdict("press cmd+q").action == "confirm"
