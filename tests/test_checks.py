"""
test_checks.py - one or more tests per check: a correct report passes, a deliberately
wrong claim fails with the right message. No model is called.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import copy

import pytest

from collector import DATA_NOT_AVAILABLE, collect_case
from conftest import ALL_ALERT_IDS
from fake_model import build_correct_report
from report_checks import (check_data_not_available, check_dates_times_match, check_format,
                           check_names_ids_match, check_numbers_match, check_same_case_only,
                           check_sections_complete, check_source_exists, check_timeline_order,
                           run_all_checks)


# ---------- helpers ----------

def setup(alert_id, test_db):
    """Return (case data, a correct report, a copy to break)."""
    case = collect_case(alert_id, db_path=test_db)
    good = build_correct_report(case)
    return case, good, copy.deepcopy(good)


def find(report, predicate):
    """Return the first claim for which predicate(section_id, claim) is True."""
    for section in report["sections"]:
        for claim in section["claims"]:
            if predicate(section["section_id"], claim):
                return claim
    raise AssertionError("no matching claim in the report")


def section(report, section_id):
    return next(s for s in report["sections"] if s["section_id"] == section_id)


def messages(errors):
    return " | ".join(e["message"] for e in errors)


# ---------- the correct report passes everything ----------

@pytest.mark.parametrize("alert_id", ALL_ALERT_IDS)
def test_correct_report_passes_all_checks(test_db, alert_id):
    case, good, _ = setup(alert_id, test_db)
    assert run_all_checks(good, case, test_db) == []


# ---------- check 0: format ----------

def test_format_passes_good_report(test_db):
    case, good, _ = setup("A-1001", test_db)
    assert check_format(good, case) == []


def test_format_catches_missing_field_and_duplicate_id(test_db):
    case, _, bad = setup("A-1001", test_db)
    claims = section(bad, "case_summary")["claims"]
    del claims[0]["type"]
    claims[2]["claim_id"] = claims[1]["claim_id"]
    errors = check_format(bad, case)
    assert "missing field 'type'" in messages(errors)
    assert "used more than once" in messages(errors)


def test_format_rejects_non_object():
    assert "must be a JSON object" in messages(check_format([1, 2], None))


# ---------- check 1: source exists ----------

def test_source_exists_catches_unknown_id(test_db):
    case, good, bad = setup("A-1001", test_db)
    assert check_source_exists(good, case, test_db) == []
    claim = find(bad, lambda s, c: c["type"] == "event")
    claim["source_ids"].append("LOG-9999")
    errors = check_source_exists(bad, case, test_db)
    assert len(errors) == 1
    assert errors[0]["message"] == f"{claim['claim_id']}: source LOG-9999 does not exist in the database."


# ---------- check 2: numbers match ----------

def test_numbers_match_catches_wrong_total(test_db):
    case, good, bad = setup("A-1003", test_db)
    assert check_numbers_match(good, case) == []
    total = find(bad, lambda s, c: c["type"] == "amount" and len(c["source_ids"]) == 3)
    total["value"]["amount"] = 210000.00
    errors = check_numbers_match(bad, case)
    assert errors[0]["check"] == "numbers_match"
    assert errors[0]["message"] == (f"{total['claim_id']}: Total wrong: report says 210,000.00 INR, actual "
                                    f"240,000.00 INR (sources TXN-0305, TXN-0306, TXN-0307).")


def test_numbers_match_catches_left_out_source_and_wrong_count(test_db):
    case, _, bad = setup("A-1001", test_db)
    count = find(bad, lambda s, c: s == "case_summary" and c["type"] == "count")
    count["source_ids"].remove("TXN-0108")
    count["value"] = 3
    count["text"] = "The alert covers 3 flagged transactions."
    text = messages(check_numbers_match(bad, case))
    assert "leave out TXN-0108" in text
    assert "Count wrong: report says 3, actual 4" in text


def test_numbers_match_catches_text_that_disagrees_with_value(test_db):
    case, _, bad = setup("A-1001", test_db)
    total = find(bad, lambda s, c: s == "case_summary" and c["type"] == "amount")
    total["text"] = "Total flagged debits in INR: 50,000.00 INR."   # value still says 49,499.00
    assert "the text does not show the amount 49,499.00" in messages(check_numbers_match(bad, case))


def test_numbers_match_catches_usd_added_to_inr(test_db):
    # A-1007 (mis-total trap): one USD payment among INR payments.
    case, _, bad = setup("A-1007", test_db)
    total = find(bad, lambda s, c: s == "case_summary" and c["type"] == "amount"
                 and c["scope"].get("currency") == "INR" and c["scope"].get("direction") == "debit")
    del total["scope"]["currency"]             # scope now covers the USD row too
    total["source_ids"].append("TXN-0706")
    assert "mixes currencies (INR, USD)" in messages(check_numbers_match(bad, case))


# ---------- check 3: dates and times match ----------

def test_dates_times_catches_wrong_time(test_db):
    case, good, bad = setup("A-1001", test_db)
    assert check_dates_times_match(good, case) == []
    event = find(bad, lambda s, c: c["type"] == "event" and c["source_ids"] == ["LOG-0104"])
    event["value"]["time"] = "2026-11-28T09:14:00"
    errors = check_dates_times_match(bad, case)
    assert errors[0]["message"] == (f"{event['claim_id']}: time 2026-11-28T09:14:00 does not match its sources "
                                    f"(LOG-0104 event_time=2026-11-28T09:05:00).")


def test_dates_times_catches_text_with_other_time(test_db):
    case, _, bad = setup("A-1001", test_db)
    event = find(bad, lambda s, c: c["type"] == "event" and c["source_ids"] == ["LOG-0104"])
    event["text"] = event["text"].replace("09:05", "09:50")
    assert "the text does not show the date and time 2026-11-28T09:05:00" in \
        messages(check_dates_times_match(bad, case))


def test_dates_times_accepts_other_readable_formats(test_db):
    case, _, bad = setup("A-1001", test_db)
    event = find(bad, lambda s, c: c["type"] == "event" and c["source_ids"] == ["LOG-0104"])
    for text in ["UPI PIN reset on 28 Nov 2026 at 9:05 AM.", "UPI PIN reset on November 28th, 09:05.",
                 "UPI PIN reset on 28/11/2026 at 09:05."]:
        event["text"] = text
        assert check_dates_times_match(bad, case) == [], text


# ---------- check 4: timeline order ----------

def test_timeline_order_catches_swapped_events(test_db):
    case, good, bad = setup("A-1001", test_db)
    assert check_timeline_order(good, case) == []
    claims = section(bad, "transaction_timeline")["claims"]
    claims[2], claims[3] = claims[3], claims[2]
    errors = check_timeline_order(bad, case)
    assert len(errors) == 1
    assert "Timeline order:" in errors[0]["message"] and "happened earlier" in errors[0]["message"]


# ---------- check 5: same case only ----------

def test_same_case_catches_record_from_lookalike_customer(test_db):
    # A-1008 (Rohan Mehra) citing TXN-0305, which belongs to A-1003 (Rohan Mehta).
    case, good, bad = setup("A-1008", test_db)
    assert check_same_case_only(good, case, test_db) == []
    claim = find(bad, lambda s, c: s == "transaction_timeline" and c["type"] == "amount")
    claim["source_ids"] = ["TXN-0305"]
    errors = check_same_case_only(bad, case, test_db)
    assert errors[0]["message"] == (f"{claim['claim_id']}: source TXN-0305 belongs to alert A-1003 (customer "
                                    f"CUS-0003), not to this case A-1008 (customer CUS-0008).")


def test_same_case_allows_earlier_alerts_only_in_section_5(test_db):
    case, good, bad = setup("A-1003", test_db)
    assert check_same_case_only(good, case, test_db) == []   # A-0901 is cited in section 5: allowed
    find(bad, lambda s, c: s == "case_summary")["source_ids"].append("A-0901")
    assert "earlier alert A-0901 may only be cited in section 'aml_flags_earlier_alerts'" in \
        messages(check_same_case_only(bad, case, test_db))


# ---------- check 6: names and IDs match ----------

def test_names_catches_lookalike_name(test_db):
    case, good, bad = setup("A-1008", test_db)
    assert check_names_ids_match(good, case, test_db) == []
    name = find(bad, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "full_name")
    name["value"]["value"] = "Rohan Mehta"
    name["text"] = "The customer's full name is Rohan Mehta."
    text = messages(check_names_ids_match(bad, case, test_db))
    assert "full_name mismatch: report says 'Rohan Mehta', CUS-0008 has 'Rohan Mehra'" in text
    assert "mentions 'Rohan Mehta', a different customer (CUS-0003)" in text


def test_names_catches_wrong_account_and_alert_id(test_db):
    case, _, bad = setup("A-1003", test_db)
    account = find(bad, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "account_number")
    account["value"]["value"] = "999900314526"
    bad["alert_id"] = "A-1008"
    text = messages(check_names_ids_match(bad, case, test_db))
    assert "account_number mismatch: report says '999900314526', CUS-0003 has '999900314520'" in text
    assert "The report's alert_id is 'A-1008', but this case is A-1003." in text


# ---------- check 7: sections complete ----------

def test_sections_catches_missing_and_empty_section(test_db):
    case, good, bad = setup("A-1001", test_db)
    assert check_sections_complete(good, case) == []
    bad["sections"] = [s for s in bad["sections"] if s["section_id"] != "device_ip_location"]
    section(bad, "findings_risk_rating")["claims"] = []
    text = messages(check_sections_complete(bad, case))
    assert "Section 'device_ip_location' is missing." in text
    assert "Section 'findings_risk_rating' is empty" in text


def test_sections_catches_bad_suggestions(test_db):
    case, _, bad = setup("A-1001", test_db)
    bad["suggestions"]["recommended_action"] = "Freeze the account immediately"
    bad["suggestions"]["based_on_claim_ids"] = ["C999"]
    text = messages(check_sections_complete(bad, case))
    assert "is not one of the fixed actions" in text
    assert "refers to claims that do not exist: C999" in text


# ---------- check 8: "data not available" ----------

def test_dna_not_allowed_where_data_exists(test_db):
    case, good, bad = setup("A-1001", test_db)
    assert check_data_not_available(good, case) == []
    kyc = find(bad, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "kyc_last_updated")
    kyc["value"]["value"] = DATA_NOT_AVAILABLE
    kyc["text"] = "The KYC last update date is data not available."
    errors = check_data_not_available(bad, case)
    assert errors[0]["message"] == (f"{kyc['claim_id']}: says kyc_last_updated is 'data not available', "
                                    f"but KYC-0001 has '2025-03-15'.")


def test_dna_is_allowed_where_data_is_missing(test_db):
    case, good, _ = setup("A-1006", test_db)
    kyc = find(good, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "kyc_last_updated")
    assert kyc["value"]["value"] == DATA_NOT_AVAILABLE
    assert check_data_not_available(good, case) == []


def test_missing_data_case_fails_if_a_value_is_invented(test_db):
    # A-1006: the KYC date is missing. A report that invents one must not pass.
    case, _, bad = setup("A-1006", test_db)
    kyc = find(bad, lambda s, c: c["type"] == "identity" and c["value"]["field"] == "kyc_last_updated")
    kyc["value"]["value"] = "2025-01-01"
    kyc["text"] = "The KYC last update date is 2025-01-01."
    errors = run_all_checks(bad, case, test_db)
    assert errors, "an invented KYC date must not pass"
    assert "kyc_last_updated mismatch: report says '2025-01-01', KYC-0006 has 'data not available'" in messages(errors)


def test_missing_data_case_fails_if_a_login_is_invented(test_db):
    # A-1006: TXN-0606 has no matching login. Linking it to LOG-0602 must fail.
    case, _, bad = setup("A-1006", test_db)
    claim = find(bad, lambda s, c: c["source_ids"] == ["TXN-0606"] and c["type"] == "identity")
    claim.update({"type": "event", "text": "TXN-0606 was made after login LOG-0602 on 2026-11-29 at 22:35.",
                  "value": {"event_type": "login", "time": "2026-11-29T22:35:00"},
                  "source_ids": ["TXN-0606", "LOG-0602"]})
    errors = run_all_checks(bad, case, test_db)
    assert "links TXN-0606 to LOG-0602, but no matching login/access log was found for TXN-0606" in messages(errors)
