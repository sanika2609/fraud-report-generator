"""
test_guidance_checks.py - the two Step 9 checks:
  guidance_use      a case fact may never cite a guideline or past report as its source
  past_report_copy  no name or figure that appears only in a past report may appear in the new report

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import copy

from collector import collect_case
from fake_model import build_correct_report
from renderer import build_sections
from report_checks import check_guidance_use, check_past_report_copy, run_all_checks


def setup(alert_id, test_db):
    case = collect_case(alert_id, db_path=test_db)
    good = build_correct_report(case)
    return case, good, copy.deepcopy(good)


def claim(report, section_id, index=0):
    return next(s for s in report["sections"] if s["section_id"] == section_id)["claims"][index]


def messages(errors):
    return " | ".join(e["message"] for e in errors)


# ---------- guidance_use ----------

def test_correct_report_passes_both_new_checks(test_db):
    case, good, _ = setup("A-1001", test_db)
    assert check_guidance_use(good, case) == []
    assert check_past_report_copy(good, case) == []


def test_case_fact_citing_only_a_guidance_document_fails(test_db):
    case, _, bad = setup("A-1001", test_db)
    c = claim(bad, "case_summary", 1)            # "The customer's full name is Asha Verma."
    c["source_ids"] = ["GL-01"]                    # a guideline as the ONLY source of a case fact
    errors = run_all_checks(bad, case, test_db)
    text = messages(errors)
    assert f"{c['claim_id']}: cites guidance document GL-01 as its ONLY source for a case fact" in text
    assert "guidance_use" in {e["check"] for e in errors}


def test_guidance_in_source_ids_fails_even_with_a_real_source(test_db):
    case, _, bad = setup("A-1001", test_db)
    c = claim(bad, "case_summary", 1)
    c["source_ids"] = ["CUS-0001", "PR-01"]
    assert "cites guidance document PR-01 for a case fact" in messages(check_guidance_use(bad, case))


def test_guidance_in_guidance_ids_is_allowed(test_db):
    case, _, ok = setup("A-1001", test_db)
    c = claim(ok, "transaction_timeline", 0)
    c["guidance_ids"] = ["GL-02"]                  # followed GL-02 for wording: fine
    assert run_all_checks(ok, case, test_db) == []
    sections = build_sections(ok, case)            # and it is listed, labelled "not evidence"
    assert "Guidance referred to (wording and structure only, not evidence): GL-02" in \
        sections["evidence_references"]["text"]


def test_unknown_guidance_id_fails(test_db):
    case, _, bad = setup("A-1001", test_db)
    claim(bad, "case_summary", 0)["guidance_ids"] = ["GL-99"]
    assert "guidance_ids lists GL-99, which is not a known guidance document" in \
        messages(check_guidance_use(bad, case))


# ---------- past_report_copy ----------

def test_figure_copied_from_past_report_fails(test_db):
    case, _, bad = setup("A-1003", test_db)
    c = claim(bad, "case_summary", 0)
    c["text"] = "The alert ID is A-1003. Similar cases lost 37,250.00 INR."   # 37,250.00 is from PR-01
    errors = run_all_checks(bad, case, test_db)
    assert "the figure 37,250.00 appears only in past report PR-01" in messages(errors)
    assert "past_report_copy" in {e["check"] for e in errors}


def test_name_copied_from_past_report_fails(test_db):
    case, _, bad = setup("A-1005", test_db)
    claim(bad, "case_summary", 0)["text"] = "The alert ID is A-1005, like the case of Sunil Mathur."
    assert "the name 'Sunil Mathur' appears only in past report PR-02" in \
        messages(check_past_report_copy(bad, case))


def test_account_number_copied_from_past_report_fails(test_db):
    case, _, bad = setup("A-1001", test_db)
    claim(bad, "case_summary", 0)["text"] = "The alert ID is A-1001; see account 999911110001."
    assert "999,911,110,001.00 appears only in past report PR-01" in messages(check_past_report_copy(bad, case))


def test_dates_ids_and_small_counts_are_not_mistaken_for_copied_figures(test_db):
    # Every correct report for all cases is full of dates, times, IDs and small counts. None of them
    # may be reported as copied from a past report.
    for alert_id in ["A-1001", "A-1002", "A-1003", "A-1004", "A-1005", "A-1006", "A-1007", "A-1008"]:
        case, good, _ = setup(alert_id, test_db)
        assert check_past_report_copy(good, case) == [], alert_id
