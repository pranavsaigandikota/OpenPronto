from benchmarks.receipt_check import rows_right

RECEIPTS = [("2026-12-01", "Greenway Market", "84.20"), ("2026-12-03", "City Pharmacy", "17.45")]
GOOD = "date,shop,total\n2026-12-01,Greenway Market,84.20\n2026-12-03,City Pharmacy,17.45\n"


def test_a_right_table_passes_with_or_without_its_sum():
    assert rows_right(GOOD, RECEIPTS, "101.65") == (2, 0)
    assert rows_right(GOOD + "Total,,101.65\n", RECEIPTS, "101.65") == (2, 0)


def test_a_receipt_listed_twice_or_an_extra_row_fails():
    assert rows_right(GOOD + "2026-12-01,Greenway Market,84.20\n", RECEIPTS, "101.65") == (1, 1)
    assert rows_right(GOOD + "2026-12-09,Made Up Shop,5.00\n", RECEIPTS, "101.65") == (2, 1)
