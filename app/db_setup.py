"""
db_setup.py - creates the SQLite database and its 8 empty tables.

The table design comes from docs/02-design.md (section 2.3).

Run from the project folder:
    python app/db_setup.py           -> create tables (keeps existing data)
    python app/db_setup.py --reset   -> delete all tables and create them fresh
"""

import sqlite3
import sys
from pathlib import Path

# The database is one file inside the data/ folder.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "fraud_poc.db"

# All 8 tables, in an order where every table is created before
# any table that points to it (customers before alerts, and so on).
TABLES = {
    # --- added in Step 7: people who can log in, and the audit log ---
    "users": """
        CREATE TABLE IF NOT EXISTS users (
            user_id        INTEGER PRIMARY KEY AUTOINCREMENT,
            username       TEXT NOT NULL UNIQUE,
            full_name      TEXT NOT NULL,
            role           TEXT NOT NULL,          -- analyst / compliance_head / admin
            password_hash  TEXT NOT NULL,          -- never the real password
            created_at     TEXT
        )""",
    "audit_log": """
        CREATE TABLE IF NOT EXISTS audit_log (
            audit_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at  TEXT NOT NULL,             -- when
            username    TEXT,                      -- who
            action      TEXT NOT NULL,             -- what: login / generate_report / edit_section / ...
            target      TEXT,                      -- which alert or report
            details     TEXT
        )""",
    "customers": """
        CREATE TABLE IF NOT EXISTS customers (
            customer_id        TEXT PRIMARY KEY,   -- e.g. CUS-0001
            full_name          TEXT NOT NULL,
            date_of_birth      TEXT,               -- YYYY-MM-DD
            account_number     TEXT NOT NULL,
            account_type       TEXT,               -- savings / current
            account_opened_on  TEXT,
            address            TEXT,
            phone              TEXT,
            email              TEXT
        )""",
    "alerts": """
        CREATE TABLE IF NOT EXISTS alerts (
            alert_id       TEXT PRIMARY KEY,       -- e.g. A-1001
            customer_id    TEXT NOT NULL REFERENCES customers(customer_id),
            alert_type     TEXT NOT NULL,
            alert_reason   TEXT,
            risk_score     INTEGER,                -- from the fraud system, 0-100
            raised_at      TEXT NOT NULL,          -- YYYY-MM-DDTHH:MM:SS
            status         TEXT NOT NULL,          -- open / closed (before this app) / filed (needs an approved report)
            source_system  TEXT
        )""",
    "transactions": """
        CREATE TABLE IF NOT EXISTS transactions (
            txn_id                TEXT PRIMARY KEY, -- e.g. TXN-0001 (a source ID)
            alert_id              TEXT NOT NULL REFERENCES alerts(alert_id),
            customer_id           TEXT NOT NULL REFERENCES customers(customer_id),
            account_number        TEXT NOT NULL,
            txn_time              TEXT NOT NULL,
            amount                REAL NOT NULL,    -- always positive
            currency              TEXT NOT NULL,    -- INR / USD ...
            direction             TEXT NOT NULL,    -- debit / credit
            channel               TEXT,             -- UPI / NEFT / IMPS / card / ATM
            counterparty_name     TEXT,
            counterparty_account  TEXT,
            description           TEXT,
            balance_after         REAL,
            flagged_by_alert      INTEGER NOT NULL DEFAULT 0  -- 1 = the fraud system included it in the alert
        )""",
    "kyc_aml": """
        CREATE TABLE IF NOT EXISTS kyc_aml (
            kyc_id              TEXT PRIMARY KEY,   -- e.g. KYC-0001 (a source ID)
            alert_id            TEXT NOT NULL REFERENCES alerts(alert_id),
            customer_id         TEXT NOT NULL REFERENCES customers(customer_id),
            kyc_status          TEXT,               -- verified / pending / expired
            kyc_last_updated    TEXT,
            id_document_type    TEXT,
            id_document_number  TEXT,               -- masked dummy value
            risk_category       TEXT,               -- low / medium / high
            pep_flag            INTEGER,            -- 1 = yes, 0 = no
            sanctions_hit       INTEGER,            -- 1 = yes, 0 = no
            aml_notes           TEXT,
            checked_at          TEXT
        )""",
    "devices_logs": """
        CREATE TABLE IF NOT EXISTS devices_logs (
            log_id            TEXT PRIMARY KEY,     -- e.g. LOG-0001 (a source ID)
            alert_id          TEXT NOT NULL REFERENCES alerts(alert_id),
            customer_id       TEXT NOT NULL REFERENCES customers(customer_id),
            event_time        TEXT NOT NULL,
            event_type        TEXT NOT NULL,        -- login / password_change / ...
            device_id         TEXT,
            device_type       TEXT,                 -- android / ios / web
            ip_address        TEXT,
            location_city     TEXT,
            location_country  TEXT,
            outcome           TEXT,                 -- success / fail
            details           TEXT
        )""",
    "reports": """
        CREATE TABLE IF NOT EXISTS reports (
            report_id          TEXT PRIMARY KEY,    -- e.g. RPT-0001
            alert_id           TEXT NOT NULL REFERENCES alerts(alert_id),
            version            INTEGER NOT NULL DEFAULT 1,
            report_type        TEXT NOT NULL,       -- full / short_note
            status             TEXT NOT NULL,       -- generating / draft / needs_manual_attention / error / ... / filed
            report_json        TEXT,                -- the claims (JSON)
            report_text        TEXT,                -- the readable report
            sections_json      TEXT,                -- current text of each section + edited flag (Step 7)
            template_version   TEXT,
            prompt_version     TEXT,
            created_at         TEXT,
            updated_at         TEXT,
            final_risk_rating  TEXT,                -- decided by the analyst
            final_action       TEXT,                -- decided by the analyst
            decision_reason    TEXT,
            approved_by        TEXT,
            approved_at        TEXT,
            filed_at           TEXT
        )""",
    "analyst_feedback": """
        CREATE TABLE IF NOT EXISTS analyst_feedback (
            feedback_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id      TEXT NOT NULL REFERENCES reports(report_id),
            alert_id       TEXT NOT NULL,
            analyst_name   TEXT,
            section        TEXT,
            original_text  TEXT,
            edited_text    TEXT,
            reason         TEXT,
            category       TEXT,                    -- wrong_figure / missing_detail / wording / format / other
            created_at     TEXT
        )""",
    "loop_runs": """
        CREATE TABLE IF NOT EXISTS loop_runs (
            run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id       TEXT REFERENCES reports(report_id),
            alert_id        TEXT NOT NULL,
            attempt_no      INTEGER NOT NULL,       -- 1, 2 or 3
            checks_passed   INTEGER,
            checks_failed   INTEGER,
            errors_json     TEXT,                   -- exact errors sent back to the model
            model_name      TEXT,
            prompt_version  TEXT,
            result          TEXT,                   -- passed / retry / needs_manual_attention / model_error
            started_at      TEXT,
            finished_at     TEXT,
            duration_seconds REAL                   -- time taken by this attempt (added in Step 6)
        )""",
}

# Step 8A: rules the DATABASE itself enforces, so no page, script or typed SQL can break them.
# An alert may become "filed" only when it has an APPROVED report (approved_at set, status approved/filed).
_FILED_RULE = """
    WHEN NEW.status = 'filed' AND NOT EXISTS (
        SELECT 1 FROM reports
        WHERE reports.alert_id = NEW.alert_id
          AND reports.status IN ('approved', 'filed')
          AND reports.approved_at IS NOT NULL)
    BEGIN
        SELECT RAISE(ABORT, 'An alert can be filed only when it has an approved report.');
    END"""
TRIGGERS = {
    "alert_filed_needs_approval_on_update":
        "CREATE TRIGGER IF NOT EXISTS alert_filed_needs_approval_on_update "
        "BEFORE UPDATE OF status ON alerts" + _FILED_RULE,
    "alert_filed_needs_approval_on_insert":
        "CREATE TRIGGER IF NOT EXISTS alert_filed_needs_approval_on_insert "
        "BEFORE INSERT ON alerts" + _FILED_RULE,
}


def get_connection(db_path=None):
    """Open the database file (it is created if it does not exist yet).

    db_path is optional: the tests pass a temporary file so they never touch
    the real database. Normal scripts leave it out and get data/fraud_poc.db.
    """
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")  # make SQLite enforce REFERENCES
    return conn


def create_tables(conn, reset=False):
    """Create all 8 tables. With reset=True, drop them first (all data is lost)."""
    if reset:
        # Drop in reverse order, so no table is dropped while another still points to it.
        for name in reversed(list(TABLES)):
            conn.execute(f"DROP TABLE IF EXISTS {name}")
    for sql in TABLES.values():
        conn.execute(sql)
    for sql in TRIGGERS.values():   # Step 8A: the "filed only after approval" rule
        conn.execute(sql)
    conn.commit()


if __name__ == "__main__":
    reset = "--reset" in sys.argv
    conn = get_connection()
    create_tables(conn, reset=reset)
    conn.close()
    print(f"Database ready: {DB_PATH}")
    print("Tables:", ", ".join(TABLES))
    if reset:
        print("(--reset used: all old data was deleted)")
