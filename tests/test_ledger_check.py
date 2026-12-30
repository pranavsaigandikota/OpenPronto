"""The app's own check of a receipts spreadsheet: every receipt exactly once, in whole cents, or it is not verified."""
import os
import time

import pytest

from openpronto.chat import ledger_check

ASK = "Make a spreadsheet of the receipts in this folder, with a total."
RECEIPTS = (("Greenway Market", "84.20"), ("City Pharmacy", "40.05"), ("Volt Electronics", "183.99"))


@pytest.fixture
def folder(tmp_path):
    for i, (shop, total) in enumerate(RECEIPTS, 1):
        (tmp_path / f"r{i}.txt").write_text(f"{shop}\nDate: 2026-12-0{i}\nSubtotal: 1.00\nTotal: {total}\n", encoding="utf-8")
    return tmp_path


def sheet(folder, rows, total="308.24", head="Shop,Date,Amount"):
    lines = [head] + [f"{shop},2026-12-01,{amount}" for shop, amount in rows] + ([f"Total,,{total}"] if total else [])
    (folder / "expenses.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def check(folder, ask=ASK, since=0.0):
    return ledger_check.check(ask, [folder], since)


def test_a_right_sheet_passes(folder):
    sheet(folder, RECEIPTS)
    ok, words = check(folder)
    assert ok and "3 receipts" in words and "308.24" in words


def test_a_row_written_twice_is_refused(folder):
    sheet(folder, RECEIPTS + RECEIPTS[:1], total="392.44")
    ok, words = check(folder)
    assert not ok and "Not verified" in words and "84.20" in words and "extra" in words.lower()


def test_a_missing_receipt_is_named(folder):
    sheet(folder, RECEIPTS[:2], total="124.25")
    ok, words = check(folder)
    assert not ok and "r3.txt" in words


def test_a_wrong_total_is_refused(folder):
    sheet(folder, RECEIPTS, total="344.54")
    ok, words = check(folder)
    assert not ok and "344.54" in words and "308.24" in words


def test_a_wrong_shop_on_a_right_amount_is_refused(folder):
    sheet(folder, (("Somewhere Else", "84.20"),) + RECEIPTS[1:])
    ok, words = check(folder)
    assert not ok and "r1.txt" in words


def test_the_same_receipt_saved_twice_is_flagged(folder):
    (folder / "r1 copy.txt").write_text((folder / "r1.txt").read_text(encoding="utf-8"), encoding="utf-8")
    sheet(folder, RECEIPTS + RECEIPTS[:1], total="392.44")
    ok, words = check(folder)
    assert ok and "same receipt" in words and "r1 copy.txt" in words


def test_a_file_it_cannot_read_leaves_the_sheet_unverified(folder):
    (folder / "photo.jpg").write_bytes(b"\xff\xd8picture")
    sheet(folder, RECEIPTS)
    ok, words = check(folder)
    assert not ok and "photo.jpg" in words


def test_no_total_row_is_fine(folder):
    sheet(folder, RECEIPTS, total="")
    assert check(folder)[0]


def test_other_jobs_are_left_alone(folder):
    sheet(folder, RECEIPTS)
    assert check(folder, ask="Sort the files in this folder by type.") is None


def test_an_old_sheet_is_not_this_jobs_work(folder):
    sheet(folder, RECEIPTS)
    old = time.time() - 3600
    os.utime(folder / "expenses.csv", (old, old))
    assert check(folder, since=time.time() - 60) is None


def test_a_sheet_saved_to_the_apps_own_folder_is_checked_too(folder, tmp_path_factory):
    workspace = tmp_path_factory.mktemp("workspace")
    sheet(workspace, RECEIPTS + RECEIPTS[:1], total="392.44")
    ok, words = ledger_check.check(ASK, [folder], 0.0, (workspace,))
    assert not ok and "84.20" in words
