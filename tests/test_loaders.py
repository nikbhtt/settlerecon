from datetime import date
from decimal import Decimal

import pytest

from settlerecon.loaders import LoadError, load_bank, load_settlements, parse_amount, parse_date


@pytest.mark.parametrize("text,value", [
    ("1,23,456.70", "123456.70"), ("₹ 2,500", "2500.00"), ("Rs. 99.5", "99.50"),
    ("1,000.00 Cr", "1000.00"), ("250.00 Dr", "-250.00"), ("(75.25)", "-75.25"), ("", "0.00"), ("-", "0.00"),
])
def test_parse_amount_indian_formats(text, value):
    assert parse_amount(text) == Decimal(value)


@pytest.mark.parametrize("text", ["2026-12-04", "04/12/2026", "04-12-2026", "04 Dec 2026", "04-Dec-26", "2026-12-04T10:15:00", "04/12/2026 10:15"])
def test_parse_date_formats(text):
    assert parse_date(text) == date(2026, 12, 4)


def test_bad_values_raise_with_row_numbers(write):
    p = write("s.csv", "Settlement ID,Settled At,Gross,Fee,Tax,Net\nA,2026-12-01,100,2,0.36,97.64\nB,not a date,1,0,0,1\n")
    with pytest.raises(LoadError, match="row 3"):
        load_settlements(p)
    with pytest.raises(LoadError, match="missing column"):
        load_settlements(write("t.csv", "id,date,amount\n1,2026-12-01,5\n"))
    with pytest.raises(LoadError):
        parse_amount("12abc")


def test_header_aliases_and_bank_preamble(write):
    s = write("s.csv", "Payout ID,Payout Date,Bank Reference,Total Amount,MDR,GST,Payout Amount,Mode\n"
                       "P1,01/12/2026,utib123456789,1000,20,3.60,976.40,Card\n")
    [row] = load_settlements(s)
    assert row.utr == "UTIB123456789" and row.method == "card" and row.net == Decimal("976.40")
    b = write("b.csv", "Account: 1234\n\nDate,Particulars,Reference,Withdrawals,Deposits\n"
                       "02/12/2026,NEFT CR UTIB123456789 RAZORPAY,UTIB123456789,,976.40\n"
                       "03/12/2026,ATM,,500.00,\n")
    credits = load_bank(b)
    assert [(c.amount, c.row) for c in credits] == [(Decimal("976.40"), 4)]


def test_signed_amount_bank_export(write):
    b = write("b.csv", "Date,Description,Amount\n2026-12-02,PAYU PAYOUT,1500.00\n2026-12-02,RENT,-20000\n")
    assert [c.amount for c in load_bank(b)] == [Decimal("1500.00")]
