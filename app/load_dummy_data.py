"""
load_dummy_data.py - fills the database with the dummy cases.

It reads every case file in data/cases/ (A-1001.json ... A-1008.json),
wipes the database, and inserts the rows into the tables.

Run from the project folder:
    python app/load_dummy_data.py

Safe to run again and again: it always starts from an empty database.
"""

import json
import sqlite3
import sys
from pathlib import Path

from db_setup import DB_PATH, create_tables, get_connection
from users import create_demo_users

CASES_DIR = Path(__file__).resolve().parent.parent / "data" / "cases"


def insert_row(conn, table, row):
    """Insert one dictionary as one row. The dictionary keys are the column names."""
    columns = ", ".join(row.keys())
    placeholders = ", ".join("?" for _ in row)  # "?" lets SQLite insert values safely
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", list(row.values()))


def load_case(conn, case):
    """Insert one case (customer, alerts, KYC, transactions, logs) into the tables."""
    customer = case["customer"]
    alert = case["alert"]
    customer_id = customer["customer_id"]
    alert_id = alert["alert_id"]

    # 1. Customer first, because alerts point to customers.
    insert_row(conn, "customers", customer)

    # 2. Older alerts for the same customer (used by the "earlier alerts" report section).
    for old in case["earlier_alerts"]:
        insert_row(conn, "alerts", {**old, "customer_id": customer_id})

    # 3. The alert this case is about.
    insert_row(conn, "alerts", {**alert, "customer_id": customer_id})

    # 4. Case data. The case file does not repeat alert_id/customer_id on every row,
    #    so we add them here. This is what lets us later query "WHERE alert_id = ?".
    links = {"alert_id": alert_id, "customer_id": customer_id}
    for row in case["kyc_aml"]:
        insert_row(conn, "kyc_aml", {**row, **links})
    for row in case["transactions"]:
        insert_row(conn, "transactions", {**row, **links, "account_number": customer["account_number"]})
    for row in case["devices_logs"]:
        insert_row(conn, "devices_logs", {**row, **links})

    return alert_id, len(case["transactions"])


def load_all_cases(conn):
    """Wipe the tables and load every case file. Returns a list of (file name, alert_id, txn count).

    If an ID is used twice (e.g. two rows called TXN-0101) or a link is wrong,
    SQLite raises IntegrityError and nothing is saved.
    """
    case_files = sorted(CASES_DIR.glob("*.json"))
    if not case_files:
        raise FileNotFoundError(f"No case files found in {CASES_DIR}")

    create_tables(conn, reset=True)  # start from empty tables every time
    loaded = []
    try:
        for path in case_files:
            case = json.loads(path.read_text(encoding="utf-8"))
            alert_id, txn_count = load_case(conn, case)
            loaded.append((path.name, alert_id, txn_count))
        create_demo_users(conn)  # Step 7: analyst1, compliance1, admin1 (demo passwords in the docs)
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise sqlite3.IntegrityError(f"while loading {path.name}: {error}") from error
    return loaded


def main():
    conn = get_connection()
    try:
        loaded = load_all_cases(conn)
    except (FileNotFoundError, sqlite3.IntegrityError) as error:
        print(f"STOPPED: {error}")
        print("Nothing was saved. Fix the case file and run again.")
        sys.exit(1)

    for file_name, alert_id, txn_count in loaded:
        warning = "" if 5 <= txn_count <= 15 else "  <-- WARNING: should have 5 to 15 transactions"
        print(f"Loaded {alert_id} from {file_name}: {txn_count} transactions{warning}")

    # Show how many rows each table now has.
    print(f"\nDatabase: {DB_PATH}")
    for table in ["alerts", "customers", "transactions", "kyc_aml", "devices_logs",
                  "reports", "analyst_feedback", "loop_runs", "users", "audit_log"]:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<17} {count:>3} rows")
    conn.close()


if __name__ == "__main__":
    main()
