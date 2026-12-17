"""Markdown, CSV and JSON reports."""
from __future__ import annotations

import csv
import io
import json

from .reconcile import Result


def _r(d) -> str:
    return f"{d:,.2f}"


def to_markdown(res: Result, n_settlements: int) -> str:
    t = res.totals
    counts = {}
    for f in res.findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    lines = [
        "# Settlement reconciliation",
        "",
        f"{n_settlements} settlements, {len(res.matches)} matched to bank credits "
        f"({sum(1 for m in res.match_method.values() if m == 'utr')} by UTR, "
        f"{sum(1 for m in res.match_method.values() if m != 'utr')} by amount and date).",
        "",
        "| | Amount (INR) |",
        "|---|---:|",
        f"| Gross collected | {_r(t['gross'])} |",
        f"| Gateway fees | {_r(t['fee'])} |",
        f"| GST on fees | {_r(t['tax'])} |",
        f"| Net expected | {_r(t['net_expected'])} |",
        f"| Received (matched) | {_r(t['received'])} |",
        f"| **Money at risk** | **{_r(res.at_risk)}** |",
        "",
        f"Findings: {counts.get('critical', 0)} critical, {counts.get('high', 0)} high, "
        f"{counts.get('medium', 0)} medium, {counts.get('info', 0)} info.",
        "",
    ]
    if res.findings:
        lines += ["| Severity | Settlement | Check | At risk | Detail |", "|---|---|---|---:|---|"]
        for f in res.findings:
            amt = _r(f.amount) if f.amount else "-"
            lines.append(f"| {f.severity.upper()} | {f.settlement_id} | {f.kind} | {amt} | {f.message.replace('|', '/')} |")
    else:
        lines.append("Everything reconciles.")
    return "\n".join(lines) + "\n"


def to_csv(res: Result) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["severity", "kind", "settlement_id", "amount", "message"], lineterminator="\n")
    w.writeheader()
    for f in res.findings:
        w.writerow(f.as_row())
    return buf.getvalue()


def to_json(res: Result) -> str:
    return json.dumps({
        "totals": {k: f"{v:.2f}" for k, v in res.totals.items()},
        "at_risk": f"{res.at_risk:.2f}",
        "matches": {sid: {"bank_row": c.row, "date": c.date.isoformat(), "amount": f"{c.amount:.2f}", "method": res.match_method[sid]}
                    for sid, c in res.matches.items()},
        "findings": [f.as_row() for f in res.findings],
    }, indent=2, ensure_ascii=False)
