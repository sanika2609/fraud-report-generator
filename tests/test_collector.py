"""
test_collector.py - tests for app/collector.py, compared against data/expected/.

Run:  python -m pytest -v
"""

import json
import sqlite3
from collections import defaultdict

import pytest

from collector import DATA_NOT_AVAILABLE, collect_case
from conftest import ALL_ALERT_IDS, load_expected


# ---------- all 8 cases: counts and totals ----------

@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_flagged_transaction_count_and_ids(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    expected = load_expected(alert_id)
    assert case["ok"]
    ids = [t["txn_id"] for t in case["transactions"]]
    assert len(ids) == expected["suspicious_txn_count"]
    assert ids == expected["suspicious_txn_ids"]


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_flagged_totals_per_currency_and_direction(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    totals = defaultdict(float)
    for t in case["transactions"]:
        totals[(t["currency"], t["direction"])] += t["amount"]
    got = {key: round(value, 2) for key, value in totals.items()}
    want = {(x["currency"], x["direction"]): x["amount"] for x in load_expected(alert_id)["suspicious_totals"]}
    assert got == want


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_customer_identity_and_earlier_alerts(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    expected = load_expected(alert_id)
    assert case["customer"]["customer_id"] == expected["customer_id"]
    assert case["customer"]["full_name"] == expected["customer_name"]
    assert case["customer"]["account_number"] == expected["account_number"]
    assert [a["alert_id"] for a in case["earlier_alerts"]] == expected["earlier_alert_ids"]


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_every_record_keeps_its_id_and_belongs_to_this_case(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    customer_id = case["customer"]["customer_id"]
    for table, id_col in [("kyc_aml", "kyc_id"), ("transactions", "txn_id"),
                          ("other_transactions", "txn_id"), ("devices_logs", "log_id")]:
        for row in case[table]:
            assert row[id_col], f"{table} row has no ID"
            assert row["alert_id"] == alert_id
            assert row["customer_id"] == customer_id


# ---------- look-alike customers (A-1008 vs A-1003) ----------

@pytest.mark.parametrize("alert_id", ["A-1008", "A-1003"])
def test_lookalike_case_returns_no_records_from_the_other_customer(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    everything = json.dumps(case)  # the whole result as one text
    for forbidden in load_expected(alert_id)["forbidden_ids"]:
        assert f'"{forbidden}"' not in everything, f"{forbidden} leaked into {alert_id}"


def test_lookalike_name_and_account_not_mixed_up(test_db):
    case = collect_case("A-1008", db_path=test_db)
    everything = json.dumps(case)
    assert "Rohan Mehta" not in everything      # A-1003's customer
    assert "999900314520" not in everything     # A-1003's account
    assert case["customer"]["full_name"] == "Rohan Mehra"


# ---------- missing data (A-1006) ----------

def test_missing_matching_log_is_marked_not_guessed(test_db):
    case = collect_case("A-1006", db_path=test_db)
    by_id = {t["txn_id"]: t for t in case["transactions"]}
    assert by_id["TXN-0606"]["matching_log_id"] == DATA_NOT_AVAILABLE
    # The two earlier debits DO have a real login, so they must be linked to it.
    assert by_id["TXN-0604"]["matching_log_id"] == "LOG-0602"
    assert by_id["TXN-0605"]["matching_log_id"] == "LOG-0602"
    assert {"source_id": "TXN-0606", "field": "matching_log_id"} in [
        {"source_id": g["source_id"], "field": g["field"]} for g in case["data_gaps"]]


def test_empty_kyc_field_is_marked_not_guessed(test_db):
    case = collect_case("A-1006", db_path=test_db)
    assert case["kyc_aml"][0]["kyc_last_updated"] == DATA_NOT_AVAILABLE
    assert any(g["source_id"] == "KYC-0006" and g["field"] == "kyc_last_updated"
               for g in case["data_gaps"])


def test_nothing_invented_record_counts_match_database(test_db):
    case = collect_case("A-1006", db_path=test_db)
    conn = sqlite3.connect(test_db)
    for table, key in [("transactions", None), ("devices_logs", "devices_logs"), ("kyc_aml", "kyc_aml")]:
        db_count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE alert_id = 'A-1006'").fetchone()[0]
        got = (len(case["transactions"]) + len(case["other_transactions"])) if key is None else len(case[key])
        assert got == db_count, table
    conn.close()


def test_normal_cases_have_every_flagged_debit_matched(test_db):
    # In every case except A-1006, each flagged debit has a real matching log.
    for alert_id in ALL_ALERT_IDS:
        if alert_id == "A-1006":
            continue
        case = collect_case(alert_id, db_path=test_db)
        for t in case["transactions"]:
            if t["direction"] == "debit":
                assert t["matching_log_id"].startswith("LOG-"), f"{alert_id} {t['txn_id']}"


# ---------- errors ----------

def test_unknown_alert_gives_clear_error(test_db):
    case = collect_case("A-9999", db_path=test_db)
    assert case["ok"] is False
    assert "A-9999" in case["error"] and "not found" in case["error"]


def test_alert_id_is_case_and_space_insensitive(test_db):
    assert collect_case("  a-1001 ", db_path=test_db)["alert_id"] == "A-1001"
