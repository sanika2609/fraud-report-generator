"""
audit.py - the audit log: who did what, and when.

Every login, report generation, edit, re-check, approval, rejection and filing
calls write_audit(). Rows are only ever added, never changed or deleted.
"""

from datetime import datetime

from db_setup import get_connection


def write_audit(db_path, username, action, target="", details=""):
    """Add one row to the audit_log table."""
    conn = get_connection(db_path)
    conn.execute("INSERT INTO audit_log (created_at, username, action, target, details) VALUES (?, ?, ?, ?, ?)",
                 (datetime.now().isoformat(timespec="seconds"), username, action, target, details))
    conn.commit()
    conn.close()
