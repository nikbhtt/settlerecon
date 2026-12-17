"""Load gateway settlement reports and bank statements from CSV.

Gateways and banks name their columns differently, so each field has a list
of accepted header aliases (case and punctuation are ignored). Amounts are
parsed into Decimal paise-exact values and accept Indian digit grouping
("1,23,456.70"), a rupee sign and "Cr"/"Dr" suffixes. Dates accept ISO,
DD/MM/YYYY, DD-MM-YYYY and "12 Dec 2026".
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

SETTLEMENT_COLS = {
    "settlement_id": ["settlement id", "settlement_id", "id", "payout id", "settlement reference"],
    "date": ["settlement date", "settled at", "settled on", "date", "payout date", "created at"],
    "utr": ["utr", "utr number", "bank reference", "bank ref", "rrn"],
    "gross": ["gross amount", "gross", "amount", "transaction amount", "total amount"],
    "fee": ["fee", "fees", "mdr", "mdr fee", "commission", "charges"],
    "tax": ["tax", "gst", "gst on fee", "tax on fee", "service tax"],
    "net": ["net amount", "net", "settlement amount", "amount settled", "payout amount"],
    "method": ["method", "payment method", "mode", "instrument"],
}
BANK_COLS = {
    "date": ["date", "txn date", "transaction date", "value date", "posting date"],
    "narration": ["narration", "description", "particulars", "remarks", "details"],
    "ref": ["ref", "reference", "ref no", "cheque/ref no", "chq/ref no", "utr", "reference number"],
    "credit": ["credit", "deposit", "cr amount", "credit amount", "deposits"],
    "debit": ["debit", "withdrawal", "dr amount", "debit amount", "withdrawals"],
    "amount": ["amount", "txn amount"],
}
REQUIRED_SETTLEMENT = ("settlement_id", "date", "gross", "fee", "tax", "net")
REQUIRED_BANK = ("date", "narration")


class LoadError(ValueError):
    pass


@dataclass(frozen=True)
class Settlement:
    settlement_id: str
    date: date
    utr: str
    gross: Decimal
    fee: Decimal
    tax: Decimal
    net: Decimal
    method: str
    row: int


@dataclass(frozen=True)
class BankCredit:
    date: date
    narration: str
    ref: str
    amount: Decimal
    row: int


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9/]+", " ", s.lower()).strip()


def _map_headers(headers: list[str], spec: dict[str, list[str]], required: tuple[str, ...], what: str) -> dict[str, str]:
    norm = {_key(h): h for h in headers}
    found: dict[str, str] = {}
    for field, aliases in spec.items():
        for a in aliases:
            if _key(a) in norm:
                found[field] = norm[_key(a)]
                break
    missing = [f for f in required if f not in found]
    if missing:
        raise LoadError(f"{what}: missing column(s) {', '.join(missing)}; found {', '.join(headers)}")
    return found


def parse_amount(text: str) -> Decimal:
    s = (text or "").strip()
    if not s or s in {"-", "--"}:
        return Decimal("0")
    neg = s.startswith("(") and s.endswith(")") or s.lower().endswith("dr") or s.startswith("-")
    s = re.sub(r"(?i)(inr|rs\.?|₹|cr|dr|[(),\s-])", "", s)
    try:
        v = Decimal(s)
    except InvalidOperation:
        raise LoadError(f"not an amount: {text!r}") from None
    return (-v if neg else v).quantize(Decimal("0.01"))


_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%d-%b-%y")


def parse_date(text: str) -> date:
    s = (text or "").strip()
    s = re.split(r"[T ](?=\d{1,2}:\d{2})", s)[0]  # drop a time part
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise LoadError(f"not a date: {text!r}")


def _rows(path: str | Path, spec: dict[str, list[str]]):
    text = Path(path).read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    # Bank exports often start with account details: the header is the line
    # (among the first 30) whose cells match the most known column names.
    known = {_key(a) for aliases in spec.values() for a in aliases}
    best, start = 0, 0
    for i, cells in enumerate(csv.reader(lines[:30])):
        score = sum(1 for c in cells if _key(c) in known)
        if score > best:
            best, start = score, i
    reader = csv.DictReader(lines[start:])
    return reader, start


def load_settlements(path: str | Path) -> list[Settlement]:
    reader, start = _rows(path, SETTLEMENT_COLS)
    cols = _map_headers(reader.fieldnames or [], SETTLEMENT_COLS, REQUIRED_SETTLEMENT, "settlements")
    out = []
    for n, r in enumerate(reader, start=start + 2):
        if not (r.get(cols["settlement_id"]) or "").strip():
            continue
        try:
            out.append(Settlement(
                settlement_id=r[cols["settlement_id"]].strip(),
                date=parse_date(r[cols["date"]]),
                utr=(r.get(cols.get("utr", ""), "") or "").strip().upper(),
                gross=parse_amount(r[cols["gross"]]),
                fee=parse_amount(r[cols["fee"]]),
                tax=parse_amount(r[cols["tax"]]),
                net=parse_amount(r[cols["net"]]),
                method=(r.get(cols.get("method", ""), "") or "").strip().lower(),
                row=n,
            ))
        except LoadError as e:
            raise LoadError(f"settlements row {n}: {e}") from None
    return out


def load_bank(path: str | Path) -> list[BankCredit]:
    reader, start = _rows(path, BANK_COLS)
    cols = _map_headers(reader.fieldnames or [], BANK_COLS, REQUIRED_BANK, "bank statement")
    if "credit" not in cols and "amount" not in cols:
        raise LoadError("bank statement: need a credit/deposit column or a signed amount column")
    out = []
    for n, r in enumerate(reader, start=start + 2):
        raw_date = (r.get(cols["date"]) or "").strip()
        if not raw_date:
            continue
        try:
            if "credit" in cols:
                amount = parse_amount(r.get(cols["credit"]) or "")
            else:
                amount = parse_amount(r.get(cols["amount"]) or "")
            if amount <= 0:
                continue  # debits and zero rows are not settlement credits
            out.append(BankCredit(
                date=parse_date(raw_date),
                narration=" ".join((r.get(cols["narration"]) or "").split()),
                ref=(r.get(cols.get("ref", ""), "") or "").strip().upper(),
                amount=amount,
                row=n,
            ))
        except LoadError as e:
            raise LoadError(f"bank row {n}: {e}") from None
    return out
