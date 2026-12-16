"""
view_case.py - prints one case from the database in a readable way.

Run from the project folder:
    python app/view_case.py A-1001

Every query is filtered by the alert ID (or by the alert's customer, for
earlier alerts only), the same rule the real app will follow.
"""

import sys

from db_setup import DB_PATH, get_connection


def show(value):
    """Print empty values clearly instead of 'None'."""
    return "(empty)" if value in (None, "") else str(value)


def money(amount, currency):
    return "(empty)" if amount is None else f"{amount:,.2f} {currency}"


def heading(title):
    print(f"\n=== {title} " + "=" * (70 - len(title)))


def main():
    if len(sys.argv) != 2:
        print("Usage: python app/view_case.py <alert_id>   e.g. python app/view_case.py A-1001")
        sys.exit(1)
    alert_id = sys.argv[1].upper()

    if not DB_PATH.exists():
        print("Database not found. Run first: python app/load_dummy_data.py")
        sys.exit(1)

    conn = get_connection()
    conn.row_factory = lambda cursor, row: {col[0]: row[i] for i, col in enumerate(cursor.description)}

    alert = conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
    if alert is None:
        ids = [r["alert_id"] for r in conn.execute("SELECT alert_id FROM alerts ORDER BY alert_id")]
        print(f"Alert {alert_id} not found. Available: {', '.join(ids)}")
        sys.exit(1)

    # --- Alert ---
    heading(f"ALERT {alert['alert_id']}")
    print(f"Type: {alert['alert_type']}   Risk score: {alert['risk_score']}   Status: {alert['status']}")
    print(f"Raised at: {alert['raised_at']}   By: {alert['source_system']}")
    print(f"Reason: {alert['alert_reason']}")

    # --- Customer ---
    c = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (alert["customer_id"],)).fetchone()
    heading(f"CUSTOMER {c['customer_id']}")
    print(f"Name: {c['full_name']}   Date of birth: {c['date_of_birth']}")
    print(f"Account: {c['account_number']} ({c['account_type']}, opened {c['account_opened_on']})")
    print(f"Address: {c['address']}   Phone: {c['phone']}   Email: {c['email']}")

    # --- KYC / AML ---
    heading("KYC / AML")
    for k in conn.execute("SELECT * FROM kyc_aml WHERE alert_id = ?", (alert_id,)):
        print(f"[{k['kyc_id']}] Status: {show(k['kyc_status'])}   Last updated: {show(k['kyc_last_updated'])}")
        print(f"  ID document: {show(k['id_document_type'])} {show(k['id_document_number'])}   Risk: {show(k['risk_category'])}")
        print(f"  PEP: {'YES' if k['pep_flag'] else 'no'}   Sanctions hit: {'YES' if k['sanctions_hit'] else 'no'}")
        print(f"  AML notes: {show(k['aml_notes'])}")

    # --- Earlier alerts (same customer, other alerts) ---
    heading("EARLIER ALERTS (same customer)")
    earlier = conn.execute(
        "SELECT * FROM alerts WHERE customer_id = ? AND alert_id != ? AND raised_at < ? ORDER BY raised_at",
        (alert["customer_id"], alert_id, alert["raised_at"])).fetchall()
    if not earlier:
        print("None")
    for e in earlier:
        print(f"[{e['alert_id']}] {e['raised_at']}  {e['alert_type']}  ({e['status']})")

    # --- Transactions ---
    heading("TRANSACTIONS  (* = flagged by the alert)")
    print(f"  {'txn_id':<9} {'time':<19} {'dir':<6} {'amount':>16}  {'channel':<6} counterparty")
    flagged = 0
    for t in conn.execute("SELECT * FROM transactions WHERE alert_id = ? ORDER BY txn_time", (alert_id,)):
        mark = "*" if t["flagged_by_alert"] else " "
        flagged += t["flagged_by_alert"]
        print(f"{mark} {t['txn_id']:<9} {t['txn_time']:<19} {t['direction']:<6} "
              f"{money(t['amount'], t['currency']):>16}  {t['channel']:<6} {t['counterparty_name']}")
    print(f"Flagged transactions: {flagged}")

    # --- Device / IP / location / audit logs ---
    heading("DEVICE / IP / LOCATION / AUDIT LOGS")
    print(f"  {'log_id':<9} {'time':<19} {'event':<18} {'device':<9} {'ip':<15} {'place':<20} result")
    for g in conn.execute("SELECT * FROM devices_logs WHERE alert_id = ? ORDER BY event_time", (alert_id,)):
        place = f"{g['location_city']}, {g['location_country']}"
        print(f"  {g['log_id']:<9} {g['event_time']:<19} {g['event_type']:<18} {show(g['device_id']):<9} "
              f"{show(g['ip_address']):<15} {place:<20} {g['outcome']}")
        print(f"  {'':<9} {g['details']}")

    conn.close()


if __name__ == "__main__":
    main()
