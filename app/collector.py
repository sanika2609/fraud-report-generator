"""
collector.py - gathers all evidence for ONE alert from the database.

Main function:  collect_case(alert_id)  ->  one dictionary with everything.

Rules this file follows (from docs/01-requirements.md):
  * Plain SQL, every query filtered by this alert (and this customer).
  * Never return another customer's records, even if they look similar.
  * Every record keeps its own ID (TXN-..., LOG-..., KYC-...) for citing later.
  * Missing data is NEVER guessed. It is marked "data not available" and
    listed in data_gaps.
  * This file does NOT decide what is suspicious. "Flagged" comes from the
    bank's fraud system (column flagged_by_alert).
"""

import sqlite3
from datetime import datetime, timedelta

from db_setup import get_connection

DATA_NOT_AVAILABLE = "data not available"
NOT_APPLICABLE_CREDIT = "not applicable (money received)"

# A flagged debit is linked to the latest successful "access" event up to this
# many minutes before it (with no logout in between). This only LINKS records;
# it does not judge whether anything is fraud.
MATCH_WINDOW_MINUTES = 60

# Which log event can explain a transaction, by payment channel.
ACCESS_EVENTS_BY_CHANNEL = {
    "card": ("card_online_auth",),
    "ATM": ("atm_card_used",),
}
DEFAULT_ACCESS_EVENTS = ("login",)  # UPI, IMPS, NEFT: the customer must be logged in


class CaseDataError(Exception):
    """Raised when fetched data breaks the 'same case only' rule."""


def collect_case(alert_id, db_path=None):
    """Return all evidence for one alert as a dictionary.

    Success: {"ok": True, "alert": ..., "customer": ..., "kyc_aml": [...],
              "transactions": [...flagged...], "other_transactions": [...],
              "devices_logs": [...], "earlier_alerts": [...], "data_gaps": [...]}
    Failure: {"ok": False, "error": "<clear message>"}
    """
    alert_id = str(alert_id).strip().upper()

    conn = get_connection(db_path)
    conn.row_factory = sqlite3.Row  # lets us read columns by name
    try:
        alert = _fetch_one(conn, "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,))
        if alert is None:
            return {"ok": False, "error": f"Alert {alert_id} was not found."}

        customer_id = alert["customer_id"]
        both = (alert_id, customer_id)  # every case query uses BOTH filters

        customer = _fetch_one(conn, "SELECT * FROM customers WHERE customer_id = ?", (customer_id,))
        kyc_aml = _fetch_all(conn, """
            SELECT * FROM kyc_aml
            WHERE alert_id = ? AND customer_id = ?
            ORDER BY kyc_id""", both)
        all_txns = _fetch_all(conn, """
            SELECT * FROM transactions
            WHERE alert_id = ? AND customer_id = ?
            ORDER BY txn_time, txn_id""", both)
        devices_logs = _fetch_all(conn, """
            SELECT * FROM devices_logs
            WHERE alert_id = ? AND customer_id = ?
            ORDER BY event_time, log_id""", both)
        # The one allowed exception (report section 5): other alerts of the
        # SAME customer, raised BEFORE this one. Only ID, type, date, status.
        earlier_alerts = _fetch_all(conn, """
            SELECT alert_id, customer_id, alert_type, raised_at, status FROM alerts
            WHERE customer_id = ? AND alert_id != ? AND raised_at < ?
            ORDER BY raised_at, alert_id""", (customer_id, alert_id, alert["raised_at"]))
    finally:
        conn.close()

    # Safety net: even though the SQL already filters, double-check every row.
    try:
        _check_same_case(alert_id, customer_id, customer, kyc_aml, all_txns, devices_logs, earlier_alerts)
    except CaseDataError as error:
        return {"ok": False, "error": f"Stopped: {error}"}

    flagged = [t for t in all_txns if t["flagged_by_alert"] == 1]
    other = [t for t in all_txns if t["flagged_by_alert"] != 1]
    data_gaps = []

    # Link each flagged transaction to the log event that explains it (if any).
    for txn in flagged:
        txn["matching_log_id"] = _find_matching_log(txn, devices_logs)
        if txn["matching_log_id"] == DATA_NOT_AVAILABLE:
            data_gaps.append(_gap(txn["txn_id"], "matching_log_id",
                                  "No login/access log found for this transaction."))

    # Whole records that are missing.
    if customer is None:
        data_gaps.append(_gap(customer_id, "customer", "Customer record not found."))
    if not kyc_aml:
        data_gaps.append(_gap(alert_id, "kyc_aml", "No KYC/AML record for this case."))
    if not flagged:
        data_gaps.append(_gap(alert_id, "transactions", "No flagged transactions for this case."))
    if not devices_logs:
        data_gaps.append(_gap(alert_id, "devices_logs", "No device or audit logs for this case."))

    # Empty fields inside records: replace with the marker, never a guess.
    _mark_empty_fields(alert, alert_id, data_gaps)
    if customer is not None:
        _mark_empty_fields(customer, customer_id, data_gaps)
    for row in kyc_aml:
        _mark_empty_fields(row, row["kyc_id"], data_gaps)
    for row in flagged + other:
        _mark_empty_fields(row, row["txn_id"], data_gaps)
    for row in devices_logs:
        _mark_empty_fields(row, row["log_id"], data_gaps)

    return {
        "ok": True,
        "alert_id": alert_id,
        "alert": alert,
        "customer": customer,
        "kyc_aml": kyc_aml,
        "transactions": flagged,
        "other_transactions": other,
        "devices_logs": devices_logs,
        "earlier_alerts": earlier_alerts,
        "data_gaps": data_gaps,
    }


# ---------- small helpers ----------

def _fetch_one(conn, sql, params):
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def _fetch_all(conn, sql, params):
    return [dict(row) for row in conn.execute(sql, params)]


def _gap(source_id, field, message):
    return {"source_id": source_id, "field": field, "status": DATA_NOT_AVAILABLE, "message": message}


def _check_same_case(alert_id, customer_id, customer, kyc_aml, txns, logs, earlier_alerts):
    """Raise CaseDataError if any row belongs to another alert or customer."""
    if customer is not None and customer["customer_id"] != customer_id:
        raise CaseDataError(f"customer {customer['customer_id']} does not belong to {alert_id}")
    for table, rows, id_col in [("kyc_aml", kyc_aml, "kyc_id"),
                                ("transactions", txns, "txn_id"),
                                ("devices_logs", logs, "log_id")]:
        for row in rows:
            if row["alert_id"] != alert_id or row["customer_id"] != customer_id:
                raise CaseDataError(f"{table} row {row[id_col]} belongs to another case")
    for row in earlier_alerts:
        if row["customer_id"] != customer_id:
            raise CaseDataError(f"earlier alert {row['alert_id']} belongs to another customer")


def _find_matching_log(txn, logs):
    """Return the log_id that explains a flagged debit, or DATA_NOT_AVAILABLE."""
    if txn["direction"] != "debit":
        return NOT_APPLICABLE_CREDIT

    allowed = ACCESS_EVENTS_BY_CHANNEL.get(txn["channel"], DEFAULT_ACCESS_EVENTS)
    txn_time = datetime.fromisoformat(txn["txn_time"])
    earliest = txn_time - timedelta(minutes=MATCH_WINDOW_MINUTES)

    best = None
    for log in logs:  # logs are already sorted by time
        log_time = datetime.fromisoformat(log["event_time"])
        if log_time > txn_time:
            break
        if log_time < earliest:
            continue
        if log["event_type"] in allowed and log["outcome"] == "success":
            best = log
        elif log["event_type"] == "logout" and best and log["device_id"] == best["device_id"]:
            best = None  # that session ended before the transaction
    return best["log_id"] if best else DATA_NOT_AVAILABLE


def _mark_empty_fields(record, source_id, data_gaps):
    """Replace empty values (None or blank text) with the marker and record a gap."""
    for field, value in record.items():
        if value is None or (isinstance(value, str) and value.strip() == ""):
            record[field] = DATA_NOT_AVAILABLE
            data_gaps.append(_gap(source_id, field, f"'{field}' is empty in the source record."))
