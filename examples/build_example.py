"""Write a synthetic gateway settlement report and bank statement with planted problems.

Planted: one short settlement, one missing settlement, an MDR overcharge, a GST
error, a net-amount error, a duplicate credit, an unexpected gateway credit,
and one settlement that only matches by amount and date (no UTR in the bank
narration). Everything else reconciles. All names and numbers are made up.
"""
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

HERE = Path(__file__).parent
P = Decimal("0.01")


def money(x):
    return Decimal(x).quantize(P, ROUND_HALF_UP)


rows = []
bank = [["Account: XXXXXX4321  Demo Traders Pvt Ltd"], ["Statement 01-12-2026 to 16-12-2026"], [],
        ["Txn Date", "Narration", "Chq/Ref No", "Withdrawal", "Deposit", "Balance"]]
for day in range(1, 13):
    sid = f"setl_DEC{day:02d}"
    utr = f"UTIB2026{day:02d}{day * 7919 % 100000:05d}"
    method = "upi" if day % 4 == 0 else "card"
    gross = money(41000 + day * 1375.5)
    rate = Decimal("0") if method == "upi" else Decimal("0.02")
    if day == 5:
        rate = Decimal("0.0236")                      # MDR overcharge
    fee = money(gross * rate)
    tax = money(fee * Decimal("0.18"))
    if day == 7:
        tax = money(fee * Decimal("0.28"))            # wrong GST rate
    net = gross - fee - tax
    reported_net = net + Decimal("10.00") if day == 9 else net   # net does not add up
    rows.append([sid, f"2026-12-{day:02d}", utr, f"{gross}", method, f"{fee}", f"{tax}", f"{reported_net}"])
    if day == 10:
        continue                                      # missing settlement
    credit = reported_net
    if day == 3:
        credit = reported_net - Decimal("1250.00")    # short settlement
    narration = f"NEFT CR-{utr}-RAZORPAY SOFTWARE PVT LTD-SETTLEMENT" if day != 6 else "NEFT CR-RZP PAYOUT BATCH"
    ref = utr if day != 6 else "N349201"
    bank.append([f"{day + 1:02d}/12/2026", narration, ref, "", f"{credit:,.2f}", ""])
    if day == 8:
        bank.append([f"{day + 2:02d}/12/2026", f"NEFT CR-{utr}-RAZORPAY SOFTWARE PVT LTD-SETTLEMENT", utr, "", f"{credit:,.2f}", ""])
bank.append(["14/12/2026", "IMPS CR-CASHFREE PAYMENTS-REFUND ADJ", "IMPS77812", "", "3,412.00", ""])
bank.append(["15/12/2026", "ATM WDL SECTOR 18", "ATM001", "5,000.00", "", ""])

import csv
with open(HERE / "settlements.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Settlement ID", "Settled At", "UTR", "Gross Amount", "Method", "Fee", "Tax", "Net Amount"])
    w.writerows(rows)
with open(HERE / "bank.csv", "w", newline="") as f:
    csv.writer(f).writerows(bank)
print("wrote examples/settlements.csv and examples/bank.csv")
