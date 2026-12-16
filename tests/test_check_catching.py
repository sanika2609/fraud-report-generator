"""
test_check_catching.py - Phase 4, group b (tests C-1 to C-10).

For every kind of mistake and every one of the 8 dummy cases, the WHOLE loop is run with a fake model:
  attempt 1: a report with ONE deliberate mistake  -> the named check must catch it
  attempt 2: the correct report                    -> the loop must end "passed"
This proves each tally check catches its kind of mistake inside the real loop. No real model is called.

Run:  python -m pytest -v tests/test_check_catching.py   (using the .venv Python)
"""

import copy

import pytest

from collector import collect_case
from conftest import ALL_ALERT_IDS
from fake_model import build_correct_report, make_sequence_model
from loop import run_report_loop

# Another case whose records do NOT belong to the case under test (look-alikes paired on purpose).
OTHER_CASE = {"A-1001": "A-1002", "A-1002": "A-1001", "A-1003": "A-1008", "A-1004": "A-1005",
              "A-1005": "A-1004", "A-1006": "A-1007", "A-1007": "A-1006", "A-1008": "A-1003"}


def section(report, section_id):
    return next(s for s in report["sections"] if s["section_id"] == section_id)


def find(report, predicate):
    return next(c for s in report["sections"] for c in s["claims"] if predicate(s["section_id"], c))


# ---------- one function per kind of mistake ----------

def wrong_total(report, case, test_db):
    claim = find(report, lambda s, c: s == "case_summary" and c["type"] == "amount")
    claim["value"]["amount"] = round(claim["value"]["amount"] + 10000, 2)


def wrong_time(report, case, test_db):
    claim = find(report, lambda s, c: c["type"] == "event")
    claim["value"]["time"] = claim["value"]["time"][:11] + "23:59:59"


def unknown_source(report, case, test_db):
    find(report, lambda s, c: True)["source_ids"].append("TXN-9999")


def other_customers_record(report, case, test_db):
    other = collect_case(OTHER_CASE[case["alert_id"]], db_path=test_db)
    claim = find(report, lambda s, c: s == "transaction_timeline" and c["type"] == "amount")
    claim["source_ids"] = [other["transactions"][0]["txn_id"]]


def wrong_name(report, case, test_db):
    claim = find(report, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "full_name")
    name = claim["value"]["value"]
    wrong = name[:-1] + ("x" if name[-1] != "x" else "y")          # one letter different
    claim["value"]["value"] = wrong
    claim["text"] = claim["text"].replace(name, wrong)


def wrong_account(report, case, test_db):
    claim = find(report, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "account_number")
    account = claim["value"]["value"]
    wrong = account[:-1] + str((int(account[-1]) + 1) % 10)          # last digit different
    claim["value"]["value"] = wrong
    claim["text"] = claim["text"].replace(account, wrong)


def missing_section(report, case, test_db):
    report["sections"] = [s for s in report["sections"] if s["section_id"] != "device_ip_location"]


def out_of_order(report, case, test_db):
    claims = section(report, "transaction_timeline")["claims"]
    times = [c["value"]["time"] if c["type"] == "event" else c["scope"].get("from") for c in claims]
    i = next(i for i in range(len(times) - 1) if times[i] != times[i + 1])
    claims[i], claims[i + 1] = claims[i + 1], claims[i]


def guidance_as_source(report, case, test_db):
    find(report, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "full_name")["source_ids"] = ["GL-01"]


def copied_past_figure(report, case, test_db):
    claim = find(report, lambda s, c: s == "case_summary")
    claim["text"] += " A similar past case lost 37,250.00 INR."    # 37,250.00 appears only in PR-01


MISTAKES = [  # (test ID, mistake, the check that must catch it)
    ("C-1", wrong_total, "numbers_match"),
    ("C-2", wrong_time, "dates_times_match"),
    ("C-3", unknown_source, "source_exists"),
    ("C-4", other_customers_record, "same_case_only"),
    ("C-5", wrong_name, "names_ids_match"),
    ("C-6", wrong_account, "names_ids_match"),
    ("C-7", missing_section, "sections_complete"),
    ("C-8", out_of_order, "timeline_order"),
    ("C-9", guidance_as_source, "guidance_use"),
    ("C-10", copied_past_figure, "past_report_copy"),
]


@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
@pytest.mark.parametrize("test_id, mistake, expected_check", MISTAKES, ids=[m[0] for m in MISTAKES])
def test_check_catches_mistake_in_the_loop(test_db, tmp_path, alert_id, test_id, mistake, expected_check):
    case = collect_case(alert_id, db_path=test_db)
    good = build_correct_report(case)
    bad = copy.deepcopy(good)
    mistake(bad, case, test_db)

    result = run_report_loop(alert_id, model_call=make_sequence_model([bad, good]), db_path=test_db,
                             runs_dir=tmp_path)

    first = result["attempts"][0]
    assert expected_check in first["failed_checks"], \
        f"{test_id} {alert_id}: {expected_check} did not catch it. Failed checks: {first['failed_checks']}"
    assert result["status"] == "passed" and len(result["attempts"]) == 2, \
        f"{test_id} {alert_id}: loop did not end passed on attempt 2: {result['status']}"
