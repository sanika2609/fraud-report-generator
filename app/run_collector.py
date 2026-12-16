"""
run_collector.py - runs the collector and the timeline builder for one alert
and prints the result in a readable way.

Run from the project folder:
    python app/run_collector.py A-1001
"""

import sys

from collector import collect_case
from timeline import build_timeline


def money(amount, currency):
    if not isinstance(amount, (int, float)):
        return str(amount)  # e.g. "data not available"
    return f"{amount:,.2f} {currency}"


def heading(title):
    print(f"\n=== {title} " + "=" * max(3, 70 - len(title)))


def main():
    if len(sys.argv) != 2:
        print("Usage: python app/run_collector.py <alert_id>   e.g. python app/run_collector.py A-1001")
        sys.exit(1)

    case = collect_case(sys.argv[1])
    if not case["ok"]:
        print("ERROR:", case["error"])
        sys.exit(1)

    alert, customer = case["alert"], case["customer"]
    heading(f"COLLECTED EVIDENCE FOR {case['alert_id']}")
    print(f"Alert: {alert['alert_type']}, raised {alert['raised_at']}, risk score {alert['risk_score']}")
    print(f"Customer: {customer['full_name']} ({customer['customer_id']}), account {customer['account_number']}")

    heading("KYC / AML")
    for k in case["kyc_aml"]:
        print(f"[{k['kyc_id']}] {k['kyc_status']}, last updated {k['kyc_last_updated']}, "
              f"risk {k['risk_category']}, PEP {k['pep_flag']}, sanctions {k['sanctions_hit']}")

    heading("EARLIER ALERTS (same customer)")
    for e in case["earlier_alerts"] or [{"alert_id": "None"}]:
        print(" ".join(str(v) for k, v in e.items() if k != "customer_id"))

    heading(f"FLAGGED TRANSACTIONS ({len(case['transactions'])})")
    print(f"  {'txn_id':<9} {'time':<19} {'dir':<6} {'amount':>16}  matching log")
    for t in case["transactions"]:
        print(f"  {t['txn_id']:<9} {t['txn_time']:<19} {t['direction']:<6} "
              f"{money(t['amount'], t['currency']):>16}  {t['matching_log_id']}")

    print(f"\nOther (normal) transactions: {len(case['other_transactions'])}   "
          f"Device/audit log entries: {len(case['devices_logs'])}")

    heading(f"DATA GAPS ({len(case['data_gaps'])})")
    if not case["data_gaps"]:
        print("None")
    for g in case["data_gaps"]:
        print(f"  {g['source_id']:<9} {g['field']:<20} {g['status']}: {g['message']}")

    heading("TIMELINE  (* = flagged transaction)")
    for e in build_timeline(case):
        mark = "*" if e["flagged"] else " "
        amount = money(e["amount"], e["currency"]) if e["amount"] is not None else ""
        print(f"{mark} {e['time']}  {e['source_id']:<9} {e['event_type']:<18} {amount:>16}  {e['description']}")


if __name__ == "__main__":
    main()
