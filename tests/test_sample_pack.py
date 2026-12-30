"""The downloadable receipts test: its expected spreadsheet passes the app's own check."""
import zipfile
from pathlib import Path

from openpronto.chat import ledger_check

PACK = Path(__file__).resolve().parents[1] / "site" / "samples" / "receipts-test.zip"


def test_the_expected_sheet_passes_the_apps_own_check(tmp_path):
    with zipfile.ZipFile(PACK) as z:
        z.extractall(tmp_path)
    (tmp_path / "expected.csv").replace(tmp_path / "Receipts" / "expenses.csv")
    ok, words = ledger_check.check("Make a spreadsheet of the receipts, with a total.", [tmp_path / "Receipts"], 0.0)
    assert ok and "6 receipts" in words and "344.54" in words
