"""settlerecon SETTLEMENTS.csv BANK.csv [options]

Exit codes: 0 everything reconciles (info only), 1 findings at or above
--fail-on, 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .loaders import LoadError, load_bank, load_settlements
from .reconcile import SEVERITY_ORDER, Rules, reconcile
from .report import to_csv, to_json, to_markdown


def _rules(path: str | None, window: int | None) -> Rules:
    r = Rules()
    if path:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
        if "gst_rate" in cfg:
            r.gst_rate = Decimal(str(cfg["gst_rate"]))
        if "default_mdr" in cfg:
            r.default_mdr = Decimal(str(cfg["default_mdr"]))
        r.mdr.update({k.lower(): Decimal(str(v)) for k, v in cfg.get("mdr", {}).items()})
        if "window_days" in cfg:
            r.window_days = int(cfg["window_days"])
    if window is not None:
        r.window_days = window
    return r


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="settlerecon", description="Reconcile payment-gateway settlements with bank credits.")
    p.add_argument("settlements")
    p.add_argument("bank")
    p.add_argument("--as-of", help="date to judge missing settlements against (default today)")
    p.add_argument("--rules", help="JSON with gst_rate, default_mdr, mdr per method, window_days")
    p.add_argument("--window", type=int, help="days a settlement may take to reach the bank (default 3)")
    p.add_argument("--format", choices=["md", "csv", "json"], default="md")
    p.add_argument("--out")
    p.add_argument("--fail-on", choices=["critical", "high", "medium"], default="high")
    a = p.parse_args(argv)
    try:
        rules = _rules(a.rules, a.window)
        as_of = date.fromisoformat(a.as_of) if a.as_of else date.today()
        settlements = load_settlements(a.settlements)
        credits = load_bank(a.bank)
    except (OSError, LoadError, ValueError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if not settlements:
        print("error: no settlements found", file=sys.stderr)
        return 2
    res = reconcile(settlements, credits, as_of=as_of, rules=rules)
    text = {"md": lambda: to_markdown(res, len(settlements)), "csv": lambda: to_csv(res), "json": lambda: to_json(res)}[a.format]()
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    limit = SEVERITY_ORDER[a.fail_on]
    return 1 if any(SEVERITY_ORDER[f.severity] <= limit for f in res.findings) else 0
