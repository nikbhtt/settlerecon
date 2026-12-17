# settlerecon

**Check that every rupee a payment gateway says it settled actually reached your bank, and that its fees were right.**

Online businesses in India get paid through Razorpay, Cashfree, PayU and similar gateways. The gateway deducts its fee (MDR) and 18% GST on that fee, then pays the rest into the bank, usually T+1 to T+3. Finance teams are supposed to tick every settlement against the bank statement each month. In practice this happens in Excel, if at all. Problems that slip through include:

- a payout that never arrived, or arrived short after a silent chargeback or adjustment,
- card MDR charged at 2.36% when the contract says 2%, or MDR charged on UPI, which should be zero,
- GST on fees at the wrong rate, which also throws off the input tax credit,
- a payout credited twice, which is a liability to return, not income,
- a gateway credit in the bank that matches no settlement.

`settlerecon` takes the gateway's settlement report and the bank statement as CSV exports, matches them up and checks the money. It reports the amount at risk and a ranked list of findings with the rupee value of each.

## Quick start

```bash
pip install .
python examples/build_example.py      # synthetic month with 8 planted problems
settlerecon examples/settlements.csv examples/bank.csv --as-of 2026-12-16
```

# Settlement reconciliation

12 settlements, 11 matched to bank credits (10 by UTR, 1 by amount and date).

| | Amount (INR) |
|---|---:|
| Gross collected | 599,289.00 |
| Gateway fees | 9,037.90 |
| GST on fees | 1,728.08 |
| Net expected | 588,533.02 |
| Received (matched) | 533,820.24 |
| **Money at risk** | **55,027.42** |

Findings: 2 critical, 3 high, 2 medium, 0 info.

| Severity | Settlement | Check | At risk | Detail |
|---|---|---|---:|---|
| CRITICAL | setl_DEC03 | short_settlement | 1,250.00 | Bank credited ₹42,811.51 on 04 Dec; report says ₹44,061.51. Short by ₹1,250.00. |
| CRITICAL | setl_DEC10 | missing_settlement | 53,462.78 | No bank credit for ₹53,462.78 settled 10 Dec (UTR UTIB20261079190); expected by 13 Dec. |
| HIGH | setl_DEC05 | mdr_overcharge | 203.38 | Fee is 2.36% of gross for card; contracted 2.00%. Overcharged ₹172.36 plus GST. |
| HIGH | setl_DEC08 | duplicate_credit | - | UTR UTIB20260863352 was credited again on 10 Dec (₹52,004.00, bank row 13). Confirm with the bank before using it. |
| HIGH | setl_DEC09 | net_mismatch | 10.00 | Net ₹52,129.74 but gross - fee - tax = ₹52,119.74. |
| MEDIUM | - | unexpected_credit | - | Bank row 17: ₹3,412.00 on 14 Dec from "IMPS CR-CASHFREE PAYMENTS-REFUND ADJ" matches no settlement in the report. |
| MEDIUM | setl_DEC07 | gst_mismatch | 101.26 | GST on fee is ₹283.52; 18% of ₹1,012.57 is ₹182.26. |

All 8 planted problems are found. setl_DEC06 has no UTR in its bank narration, so it is matched by exact amount within the settlement window instead.

## How matching works

1. **UTR first.** The settlement's UTR is looked for in the bank reference column and the narration. If the same UTR is credited twice, the second credit is flagged as a duplicate.
2. **Then amount and date.** A remaining settlement is matched to an unused credit for exactly its net amount, on or after the settlement date and within the window (3 days by default). The closest date wins.
3. Anything still unmatched is **pending** while inside the window and **missing** after it. A bank credit that mentions a gateway but matches nothing is reported as **unexpected**.

## Checks

| Check | Severity | Money at risk |
|---|---|---|
| `missing_settlement`: no credit after the window | critical | net amount |
| `short_settlement`: credit lower than net | critical | difference |
| `mdr_overcharge`: fee / gross above contracted rate for the method | high | extra fee plus its GST |
| `net_mismatch`: net is not gross - fee - tax | high | difference |
| `duplicate_credit`: same UTR credited twice | high | none (a liability to confirm) |
| `gst_mismatch`: tax is not 18% of fee (±₹0.05 for per-transaction rounding) | medium | excess GST |
| `excess_credit`: credit higher than net | medium | none |
| `unexpected_credit`: gateway credit matching no settlement | medium | none |
| `duplicate_settlement_row` | medium | none |
| `pending`: inside the window | info | none |

Contracted rates go in a JSON file:

```json
{"default_mdr": 0.02, "mdr": {"upi": 0, "rupay_debit": 0, "amex": 0.03, "netbanking": 0.019}, "gst_rate": 0.18, "window_days": 3}
```

```bash
settlerecon settlements.csv bank.csv --rules rates.json --format csv --out findings.csv --fail-on critical
```

## Input formats

Column names are matched against common aliases, ignoring case and punctuation. For example, `Settlement ID / Payout ID`, `UTR / Bank Reference / RRN`, `Fee / MDR / Charges`, `Tax / GST`, and `Net Amount / Payout Amount`. On the bank side, `Narration / Particulars / Description` and `Deposit / Credit`, or a single signed `Amount` column. Account details above a bank statement's header row are skipped automatically.

Amounts may use Indian grouping (`1,23,456.70`), `₹` or `Rs.`, `Cr`/`Dr` and brackets for negatives. Dates may be ISO, `DD/MM/YYYY`, `DD-MM-YY`, `04 Dec 2026` or `04-Dec-26`, with or without a time. All money is handled as `Decimal`, so there are no floating-point paise errors.

**Exit codes:** `0` means it reconciles, `1` means there are findings at or above `--fail-on` (default `high`), `2` means the input was bad. This makes it easy to run as a monthly scheduled job that alerts finance.

## Development

```bash
pip install -e ".[dev]"
pytest -q
```

There are 29 tests covering amount and date formats, header aliases, bank-statement preambles, UTR and amount matching, the date window, each check, custom MDR rules, the full example, and the CLI exit codes. CI runs them on Python 3.10 and 3.12.

## Limits

- It works on settlement-level reports. Transaction-level checks (each payment to its settlement) are a natural next step.
- One gateway report at a time. Run it once per gateway against the same bank statement.
- No network access and no gateway API keys needed: it only reads the exports you give it.

MIT licensed. The example data is synthetic.
