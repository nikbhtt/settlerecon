from datetime import date
from decimal import Decimal

from settlerecon.loaders import BankCredit, Settlement, load_bank, load_settlements
from settlerecon.reconcile import Rules, reconcile

D = Decimal


def S(sid, day, gross, fee, tax, net=None, utr="", method="card"):
    gross, fee, tax = D(gross), D(fee), D(tax)
    return Settlement(sid, date(2026, 12, day), utr, gross, fee, tax, D(net) if net else gross - fee - tax, method, 0)


def C(day, amount, narration="NEFT CR RAZORPAY", ref="", row=1):
    return BankCredit(date(2026, 12, day), narration, ref, D(amount), row)


def kinds(res):
    return sorted((f.kind, f.settlement_id) for f in res.findings)


def test_clean_month_reconciles():
    s = [S("a", 1, "1000.00", "20.00", "3.60", utr="UTIB000000001"), S("b", 2, "500.00", "0.00", "0.00", method="upi")]
    c = [C(2, "976.40", ref="UTIB000000001", row=5), C(3, "500.00", narration="NEFT CR PAYOUT", row=6)]
    res = reconcile(s, c, as_of=date(2026, 12, 20))
    assert res.findings == []
    assert res.match_method == {"a": "utr", "b": "amount+date"}
    assert res.totals["received"] == D("1476.40") and res.at_risk == 0


def test_short_and_excess_credit():
    s = [S("a", 1, "1000.00", "20.00", "3.60", utr="UTIB000000001"), S("b", 1, "200.00", "4.00", "0.72", utr="UTIB000000002")]
    c = [C(2, "900.00", ref="UTIB000000001", row=1), C(2, "250.00", ref="UTIB000000002", row=2)]
    res = reconcile(s, c, as_of=date(2026, 12, 20))
    short = next(f for f in res.findings if f.kind == "short_settlement")
    assert short.amount == D("76.40") and short.severity == "critical"
    assert ("excess_credit", "b") in kinds(res)


def test_missing_versus_pending_uses_window():
    s = [S("a", 10, "1000.00", "20.00", "3.60")]
    assert kinds(reconcile(s, [], as_of=date(2026, 12, 13))) == [("pending", "a")]
    res = reconcile(s, [], as_of=date(2026, 12, 14))
    assert kinds(res) == [("missing_settlement", "a")] and res.at_risk == D("976.40")
    assert kinds(reconcile(s, [], as_of=date(2026, 12, 14), rules=Rules(window_days=5))) == [("pending", "a")]


def test_amount_match_respects_date_window_and_picks_closest():
    s = [S("a", 5, "1000.00", "20.00", "3.60")]
    early = C(4, "976.40", row=1)         # before the settlement date: not it
    late = C(12, "976.40", row=2)         # outside the window
    near = C(7, "976.40", row=3)
    nearer = C(6, "976.40", row=4)
    res = reconcile(s, [early, late, near, nearer], as_of=date(2026, 12, 20))
    assert res.matches["a"].row == 4
    assert sum(f.kind == "unexpected_credit" for f in res.findings) == 3


def test_fee_gst_and_net_checks():
    s = [
        S("over", 1, "10000.00", "236.00", "42.48"),                       # 2.36% on card
        S("upi", 1, "10000.00", "10.00", "1.80", method="upi"),            # UPI is 0% MDR
        S("gst", 1, "10000.00", "200.00", "56.00"),                        # 28% instead of 18%
        S("net", 1, "10000.00", "200.00", "36.00", net="9774.00"),         # off by 10
        S("round", 1, "10000.00", "200.00", "36.04"),                      # per-txn rounding: ok
    ]
    res = reconcile(s, [], as_of=date(2026, 12, 2))
    k = kinds(res)
    assert ("mdr_overcharge", "over") in k and ("mdr_overcharge", "upi") in k
    assert ("gst_mismatch", "gst") in k and ("net_mismatch", "net") in k
    assert not any(sid == "round" and kind != "pending" for kind, sid in k)
    over = next(f for f in res.findings if f.kind == "mdr_overcharge" and f.settlement_id == "over")
    assert over.amount == D("42.48")                                    # 36.00 extra fee + 18% GST


def test_custom_mdr_rules():
    s = [S("amex", 1, "10000.00", "300.00", "54.00", method="amex")]
    assert any(f.kind == "mdr_overcharge" for f in reconcile(s, [], as_of=date(2026, 12, 2)).findings)
    rules = Rules()
    rules.mdr["amex"] = D("0.03")
    assert not any(f.kind == "mdr_overcharge" for f in reconcile(s, [], as_of=date(2026, 12, 2), rules=rules).findings)


def test_duplicate_utr_credit_and_duplicate_rows():
    s = [S("a", 1, "1000.00", "20.00", "3.60", utr="UTIB000000001")] * 2
    c = [C(2, "976.40", ref="UTIB000000001", row=1), C(4, "976.40", narration="NEFT CR UTIB000000001", row=2)]
    k = kinds(reconcile(s, c, as_of=date(2026, 12, 20)))
    assert ("duplicate_credit", "a") in k and ("duplicate_settlement_row", "a") in k


def test_full_example_finds_every_planted_problem(example):
    settlements, bank = example
    res = reconcile(load_settlements(settlements), load_bank(bank), as_of=date(2026, 12, 16))
    assert kinds(res) == sorted([
        ("short_settlement", "setl_DEC03"), ("missing_settlement", "setl_DEC10"),
        ("mdr_overcharge", "setl_DEC05"), ("duplicate_credit", "setl_DEC08"),
        ("net_mismatch", "setl_DEC09"), ("unexpected_credit", "-"), ("gst_mismatch", "setl_DEC07"),
    ])
    assert res.match_method["setl_DEC06"] == "amount+date"
    assert len(res.matches) == 11
