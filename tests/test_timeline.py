"""
test_timeline.py - tests for app/timeline.py.

Run:  python -m pytest -v
"""

import copy
import random

import pytest

from collector import collect_case
from conftest import ALL_ALERT_IDS, load_expected
from timeline import build_timeline


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_timeline_is_in_time_order(test_db, alert_id):
    timeline = build_timeline(collect_case(alert_id, db_path=test_db))
    times = [entry["time"] for entry in timeline]
    assert times == sorted(times)


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_timeline_first_and_last_times_match_expected(test_db, alert_id):
    timeline = build_timeline(collect_case(alert_id, db_path=test_db))
    expected = load_expected(alert_id)
    assert timeline[0]["time"] == expected["first_event_time"]
    assert timeline[-1]["time"] == expected["last_event_time"]


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_timeline_has_every_record_once_with_its_source_id(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    timeline = build_timeline(case)
    want = ({t["txn_id"] for t in case["transactions"] + case["other_transactions"]}
            | {g["log_id"] for g in case["devices_logs"]})
    got = [entry["source_id"] for entry in timeline]
    assert len(got) == len(set(got))  # no duplicates
    assert set(got) == want           # nothing missing, nothing extra


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_timeline_is_the_same_even_if_input_order_changes(test_db, alert_id):
    case = collect_case(alert_id, db_path=test_db)
    shuffled = copy.deepcopy(case)
    random.Random(42).shuffle(shuffled["transactions"])
    random.Random(7).shuffle(shuffled["devices_logs"])
    assert build_timeline(shuffled) == build_timeline(case)


def test_events_at_the_same_time_always_come_out_in_the_same_order():
    # A small made-up case where three events share one timestamp.
    same = "2026-11-28T10:00:00"
    case = {
        "transactions": [
            {"txn_id": "TXN-9002", "txn_time": same, "direction": "debit", "channel": "UPI",
             "counterparty_name": "X", "amount": 10.0, "currency": "INR", "flagged_by_alert": 1},
        ],
        "other_transactions": [],
        "devices_logs": [
            {"log_id": "LOG-9003", "event_time": same, "event_type": "login", "details": "d",
             "device_id": "DEV-1", "location_city": "C", "outcome": "success"},
            {"log_id": "LOG-9001", "event_time": same, "event_type": "logout", "details": "d",
             "device_id": "DEV-1", "location_city": "C", "outcome": "success"},
        ],
    }
    order = [entry["source_id"] for entry in build_timeline(case)]
    assert order == ["LOG-9001", "LOG-9003", "TXN-9002"]  # sorted by ID when times are equal
    case["devices_logs"].reverse()
    assert [entry["source_id"] for entry in build_timeline(case)] == order


def test_flagged_marks_only_alert_transactions(test_db):
    timeline = build_timeline(collect_case("A-1001", db_path=test_db))
    flagged = [e["source_id"] for e in timeline if e["flagged"]]
    assert flagged == load_expected("A-1001")["suspicious_txn_ids"]
