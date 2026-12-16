"""
test_renderer.py - tests for app/renderer.py, checks/edit_checks.py and app/show_feedback.py.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

from collector import collect_case
from edit_checks import check_edited_text
from fake_model import build_correct_report
from prompt_builder import load_template
from renderer import build_sections, parse_lines, render_report_html
from show_feedback import summarise


def sections_for(alert_id, test_db):
    case = collect_case(alert_id, db_path=test_db)
    return case, build_sections(build_correct_report(case), case)


# ---------- renderer ----------

def test_every_template_section_is_built_in_order(test_db):
    _, sections = sections_for("A-1001", test_db)
    assert list(sections) == [s["section_id"] for s in load_template()["sections"]]
    for s in sections.values():
        assert s["text"].strip() and s["edited"] is False


def test_statements_keep_their_source_ids(test_db):
    _, sections = sections_for("A-1001", test_db)
    statements = parse_lines(sections["case_summary"]["text"])
    assert statements[0] == {"text": "The alert ID is A-1001.", "ids": ["A-1001"]}
    assert any(s["ids"] == ["TXN-0105", "TXN-0106", "TXN-0107", "TXN-0108"] for s in statements)


def test_suggestions_are_marked_as_suggestions(test_db):
    _, sections = sections_for("A-1001", test_db)
    assert "model suggestion - the analyst decides" in sections["recommended_action"]["text"]
    assert "model suggestion - the analyst decides" in sections["findings_risk_rating"]["text"]


def test_evidence_references_list_every_cited_id(test_db):
    case, sections = sections_for("A-1003", test_db)
    text = sections["evidence_references"]["text"]
    for sid in ["TXN-0305", "TXN-0306", "TXN-0307", "KYC-0003", "CUS-0003", "A-0901"]:
        assert f"[{sid}]" in text


def test_html_has_draft_mark_until_approved(test_db):
    case, sections = sections_for("A-1001", test_db)
    report = {"report_id": "RPT-0001", "version": 1, "status": "draft", "created_at": "x",
              "final_risk_rating": None, "final_action": None, "approved_by": None, "approved_at": None,
              "filed_at": None}
    assert "DRAFT - NOT APPROVED" in render_report_html(report, sections, case)
    approved = {**report, "status": "approved", "approved_by": "analyst1", "approved_at": "2026-12-01T10:00:00"}
    html = render_report_html(approved, sections, case)
    assert "DRAFT - NOT APPROVED" not in html and "Approved by analyst1" in html


# ---------- "re-run checks on my edits" ----------

def test_edit_check_accepts_correct_figures(test_db):
    case = collect_case("A-1001", db_path=test_db)
    text = "On 2026-11-28 at 09:25, 20,000.00 INR was debited. [TXN-0105]\nTotal: 49,499.00 INR in 4 payments."
    assert check_edited_text(text, case, test_db)["problems"] == []


def test_edit_check_flags_wrong_figure_other_case_and_other_customer(test_db):
    case = collect_case("A-1008", db_path=test_db)
    text = "Rohan Mehta sent 99,000.00 INR at 02:47 on 2026-11-27. [TXN-0305]"
    problems = " | ".join(check_edited_text(text, case, test_db)["problems"])
    assert "Figure 99,000.00 does not match" in problems
    assert "TXN-0305 belongs to another case" in problems
    assert "Mentions 'Rohan Mehta'" in problems


def test_edit_check_accepts_figures_from_record_notes(test_db):
    # The worked example in docs/03-development.md (Loop B).
    case = collect_case("A-1002", db_path=test_db)
    text = "The IMPS daily limit was raised from 25,000 to 1,00,000 just before the transfers. [LOG-0204]"
    assert check_edited_text(text, case, test_db)["problems"] == []


def test_edit_check_flags_unknown_time(test_db):
    case = collect_case("A-1001", db_path=test_db)
    problems = check_edited_text("Payment at 11:11 on 2026-11-28.", case, test_db)["problems"]
    assert problems == ["Time 11:11 does not match a record time of this case."]


# ---------- show_feedback ----------

def test_feedback_summary_groups_by_section_and_category():
    rows = [{"section": "case_summary", "category": "wording"},
            {"section": "case_summary", "category": "wrong_figure"},
            {"section": "case_summary", "category": "wording"},
            {"section": "whole_report", "category": "other"}]
    s = summarise(rows)
    assert s["by_section"]["case_summary"] == 3
    assert s["by_category"]["wording"] == 2
    assert s["by_pair"][("case_summary", "wording")] == 2
