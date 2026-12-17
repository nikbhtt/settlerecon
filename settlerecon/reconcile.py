"""Match settlements to bank credits and check the money.

Matching order:
1. UTR: the settlement's UTR appears in the bank reference or narration.
2. Amount and date: an unmatched credit for exactly the net amount within
   ``window_days`` after the settlement date, closest date first.

Checks on every settlement, matched or not:
- net = gross - fee - tax (to the paisa),
- tax = gst_rate x fee (default 18%, within ``tax_tolerance``),
- effective fee rate within the contracted MDR for the payment method,
- bank credit equal to net: short or excess credits are flagged,
- no credit at all after ``window_days``: missing settlement.

Bank credits that look like gateway payouts (narration names a gateway) but
match no settlement are reported as unexpected, and a UTR credited twice is
reported as a duplicate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .loaders import BankCredit, Settlement

PAISA = Decimal("0.01")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "info": 3}
GATEWAY_WORDS = ("razorpay", "cashfree", "payu", "ccavenue", "stripe", "paytm", "phonepe", "billdesk", "juspay", "easebuzz", "instamojo")


@dataclass
class Rules:
    gst_rate: Decimal = Decimal("0.18")
    mdr: dict[str, Decimal] = field(default_factory=lambda: {"upi": Decimal("0"), "rupay_debit": Decimal("0")})
    default_mdr: Decimal = Decimal("0.02")
    mdr_tolerance: Decimal = Decimal("0.0005")   # 0.05 percentage points
    tax_tolerance: Decimal = Decimal("0.05")     # rupees, for per-transaction rounding
    window_days: int = 3


@dataclass
class Finding:
    severity: str
    kind: str
    settlement_id: str
    message: str
    amount: Decimal = Decimal("0")   # money at risk, in rupees

    def as_row(self) -> dict:
        return {"severity": self.severity, "kind": self.kind, "settlement_id": self.settlement_id,
                "amount": f"{self.amount:.2f}", "message": self.message}


@dataclass
class Result:
    findings: list[Finding]
    matches: dict[str, BankCredit]
    totals: dict[str, Decimal]
    match_method: dict[str, str]

    @property
    def at_risk(self) -> Decimal:
        return sum((f.amount for f in self.findings if f.severity != "info"), Decimal("0"))


def _rupees(d: Decimal) -> str:
    return f"₹{d:,.2f}"


def _rate(rules: Rules, method: str) -> Decimal:
    return rules.mdr.get(method, rules.default_mdr)


def _check_amounts(s: Settlement, rules: Rules) -> list[Finding]:
    out = []
    expected_net = s.gross - s.fee - s.tax
    if expected_net != s.net:
        out.append(Finding("high", "net_mismatch", s.settlement_id,
                           f"Net {_rupees(s.net)} but gross - fee - tax = {_rupees(expected_net)}.",
                           abs(expected_net - s.net)))
    expected_tax = (s.fee * rules.gst_rate).quantize(PAISA, ROUND_HALF_UP)
    if abs(expected_tax - s.tax) > rules.tax_tolerance:
        out.append(Finding("medium", "gst_mismatch", s.settlement_id,
                           f"GST on fee is {_rupees(s.tax)}; {rules.gst_rate * 100:.0f}% of {_rupees(s.fee)} is {_rupees(expected_tax)}.",
                           max(s.tax - expected_tax, Decimal("0"))))
    if s.gross > 0:
        contracted = _rate(rules, s.method)
        effective = s.fee / s.gross
        if effective > contracted + rules.mdr_tolerance:
            extra = (s.fee - s.gross * contracted).quantize(PAISA, ROUND_HALF_UP)
            extra_with_tax = (extra * (1 + rules.gst_rate)).quantize(PAISA, ROUND_HALF_UP)
            out.append(Finding("high", "mdr_overcharge", s.settlement_id,
                               f"Fee is {effective * 100:.2f}% of gross{' for ' + s.method if s.method else ''}; "
                               f"contracted {contracted * 100:.2f}%. Overcharged {_rupees(extra)} plus GST.",
                               extra_with_tax))
    return out


def _utr_hits(s: Settlement, credits: list[BankCredit]) -> list[BankCredit]:
    if len(s.utr) < 8:
        return []
    return [c for c in credits if s.utr in c.ref or s.utr in c.narration.upper()]


def reconcile(settlements: list[Settlement], credits: list[BankCredit], *, as_of: date, rules: Rules | None = None) -> Result:
    rules = rules or Rules()
    findings: list[Finding] = []
    matches: dict[str, BankCredit] = {}
    method: dict[str, str] = {}
    used: set[int] = set()

    seen_ids: set[str] = set()
    for s in settlements:
        if s.settlement_id in seen_ids:
            findings.append(Finding("medium", "duplicate_settlement_row", s.settlement_id,
                                    f"Settlement appears more than once in the report (row {s.row})."))
        seen_ids.add(s.settlement_id)
        findings.extend(_check_amounts(s, rules))

    # Pass 1: UTR.
    for s in settlements:
        hits = [c for c in _utr_hits(s, credits) if c.row not in used]
        if not hits:
            continue
        first = min(hits, key=lambda c: (c.date, c.row))
        matches[s.settlement_id], method[s.settlement_id] = first, "utr"
        used.add(first.row)
        for dup in hits[1:]:
            used.add(dup.row)
            findings.append(Finding("high", "duplicate_credit", s.settlement_id,
                                    f"UTR {s.utr} was credited again on {dup.date:%d %b} ({_rupees(dup.amount)}, bank row {dup.row}). Confirm with the bank before using it.",
                                    Decimal("0")))

    # Pass 2: exact net amount within the window, closest date first.
    for s in sorted(settlements, key=lambda s: s.date):
        if s.settlement_id in matches or s.net <= 0:
            continue
        cands = [c for c in credits if c.row not in used and c.amount == s.net
                 and s.date <= c.date <= s.date + timedelta(days=rules.window_days)]
        if cands:
            c = min(cands, key=lambda c: ((c.date - s.date).days, c.row))
            matches[s.settlement_id], method[s.settlement_id] = c, "amount+date"
            used.add(c.row)

    for s in settlements:
        c = matches.get(s.settlement_id)
        if c is None:
            due = s.date + timedelta(days=rules.window_days)
            if s.net <= 0:
                continue
            if as_of > due:
                findings.append(Finding("critical", "missing_settlement", s.settlement_id,
                                        f"No bank credit for {_rupees(s.net)} settled {s.date:%d %b}"
                                        f"{' (UTR ' + s.utr + ')' if s.utr else ''}; expected by {due:%d %b}.", s.net))
            else:
                findings.append(Finding("info", "pending", s.settlement_id,
                                        f"{_rupees(s.net)} not credited yet; within the {rules.window_days}-day window until {due:%d %b}."))
            continue
        if c.amount < s.net:
            findings.append(Finding("critical", "short_settlement", s.settlement_id,
                                    f"Bank credited {_rupees(c.amount)} on {c.date:%d %b}; report says {_rupees(s.net)}. Short by {_rupees(s.net - c.amount)}.",
                                    s.net - c.amount))
        elif c.amount > s.net:
            findings.append(Finding("medium", "excess_credit", s.settlement_id,
                                    f"Bank credited {_rupees(c.amount)}, {_rupees(c.amount - s.net)} more than the report. Often a clawback reversal or a merged payout; check before booking."))

    for c in credits:
        if c.row in used:
            continue
        if any(w in c.narration.lower() for w in GATEWAY_WORDS):
            findings.append(Finding("medium", "unexpected_credit", "-",
                                    f"Bank row {c.row}: {_rupees(c.amount)} on {c.date:%d %b} from \"{c.narration[:60]}\" matches no settlement in the report."))

    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.settlement_id, f.kind))
    totals = {
        "gross": sum((s.gross for s in settlements), Decimal("0")),
        "fee": sum((s.fee for s in settlements), Decimal("0")),
        "tax": sum((s.tax for s in settlements), Decimal("0")),
        "net_expected": sum((s.net for s in settlements), Decimal("0")),
        "received": sum((c.amount for c in matches.values()), Decimal("0")),
    }
    return Result(findings, matches, totals, method)
