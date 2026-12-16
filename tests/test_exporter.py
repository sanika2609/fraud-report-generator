"""
test_exporter.py - PDF and Word export: DRAFT mark on every page until approval, every
section present, source IDs kept, the 2-page note, and an audit entry for every export.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import io
import json

import pytest
from docx import Document
from pypdf import PdfReader

from collector import collect_case
from prompt_builder import load_template
from renderer import build_sections, parse_lines
from fake_model import build_correct_report
from short_note import build_short_note
from test_web import client_for, generate, login, query, web_db  # noqa: F401  (web_db is a fixture)

DRAFT = "DRAFT - NOT APPROVED"
TITLES = [s["title"] for s in load_template()["sections"]]


def pdf_pages(data):
    return [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]


def docx_parts(data):
    doc = Document(io.BytesIO(data))
    header = " ".join(p.text for p in doc.sections[0].header.paragraphs)
    # headings[0] = the document title (Word "Title" style), then the section headings.
    headings = [p.text for p in doc.paragraphs if p.style.name == "Title" or p.style.name.startswith("Heading")]
    cells = [cell.text for table in doc.tables for row in table.rows for cell in row.cells]
    body = "\n".join([p.text for p in doc.paragraphs] + cells)   # paragraphs + the case-details table
    return header, headings, body


def export(client, report_id, fmt, kind="full"):
    response = client.get(f"/review/{report_id}/export?format={fmt}&kind={kind}")
    assert response.status_code == 200, response.get_data(as_text=True)[:300]
    return response.data


def approve(client, report_id):
    client.post(f"/review/{report_id}/approve", data={
        "risk_rating": "high", "final_action": "Restrict or freeze the account, pending review"})


@pytest.fixture
def analyst(web_db, tmp_path):  # noqa: F811
    client = client_for(web_db, tmp_path)
    login(client)
    return client


# ---------- DRAFT mark ----------

def test_draft_pdf_has_draft_mark_on_every_page(analyst):
    pages = pdf_pages(export(analyst, generate(analyst, "A-1005"), "pdf"))
    assert len(pages) >= 2                     # a multi-page report, so "every page" is really tested
    for number, text in enumerate(pages, start=1):
        assert DRAFT in text, f"page {number} has no DRAFT mark"


def test_draft_word_has_draft_mark_in_page_header(analyst):
    header, _, _ = docx_parts(export(analyst, generate(analyst), "docx"))
    assert DRAFT in header                     # the header repeats on every page in Word


def test_approved_report_exports_without_draft_mark_and_with_approver(analyst):
    report_id = generate(analyst)
    approve(analyst, report_id)
    pages = pdf_pages(export(analyst, report_id, "pdf"))
    assert all(DRAFT not in text for text in pages)
    assert "Approved by Demo Analyst One (analyst1) on" in " ".join(pages).replace("\n", " ")
    header, _, body = docx_parts(export(analyst, report_id, "docx"))
    assert DRAFT not in header and DRAFT not in body
    assert "Approved by Demo Analyst One (analyst1) on" in body
    assert "Analyst risk rating: high" in body


# ---------- contents ----------

def test_word_export_has_every_section_in_template_order_with_source_ids(analyst):
    header, headings, body = docx_parts(export(analyst, generate(analyst), "docx"))
    assert headings[1:] == TITLES              # headings[0] is the document title
    assert "[TXN-0105]" in body and "Alert" in body and "A-1001" in body
    assert "Generated" in body and "Status" in body and "draft" in body


def test_pdf_export_has_every_section_and_case_details(analyst):
    text = " ".join(pdf_pages(export(analyst, generate(analyst), "pdf"))).replace("\n", " ")
    positions = [text.find(title) for title in TITLES]
    assert all(p >= 0 for p in positions), dict(zip(TITLES, positions))
    assert positions == sorted(positions)      # in template order
    for must_have in ["A-1001", "RPT-0001", "Asha Verma", "Generated", "Status", "TXN-0105"]:
        assert must_have in text, must_have


def test_edited_section_is_marked_in_export(analyst):
    report_id = generate(analyst)
    analyst.post(f"/review/{report_id}/edit", data={"section_id": "case_summary", "category": "wording",
                                                   "reason": "r", "new_text": "The alert ID is A-1001. [A-1001]"})
    _, _, body = docx_parts(export(analyst, report_id, "docx"))
    assert "the analyst's own text, not re-checked by the tally checks" in body


# ---------- the 2-page note ----------

@pytest.mark.parametrize("alert_id", ["A-1001", "A-1002", "A-1003", "A-1004", "A-1005", "A-1006", "A-1007", "A-1008"])
def test_short_note_fits_two_pages_with_all_sections(analyst, alert_id):
    report_id = generate(analyst, alert_id)
    assert len(pdf_pages(export(analyst, report_id, "pdf", "short"))) <= 2
    _, headings, _ = docx_parts(export(analyst, report_id, "docx", "short"))
    assert headings[0] == "Investigation Note (short version)" and headings[1:] == TITLES


def test_short_note_only_contains_statements_from_the_full_report(test_db):
    case = collect_case("A-1005", db_path=test_db)
    full = build_sections(build_correct_report(case), case)
    note = build_short_note(full, case)
    full_lines = {ln for s in full.values() for ln in s["text"].splitlines()}
    for sid, section in note.items():
        for line in section["text"].splitlines():
            if line.startswith("Sources used in this note:") or line.endswith("in the full report.)"):
                continue
            assert line in full_lines, f"{sid}: '{line}' is not in the full report"
    # The note's source list matches the IDs its statements cite.
    cited = {i for s in note.values() for st in parse_lines(s["text"]) for i in st["ids"]}
    assert note["evidence_references"]["text"] == "Sources used in this note: " + ", ".join(sorted(cited))
    assert len(note["transaction_timeline"]["text"].splitlines()) <= 11   # max 10 + "more in the full report"


# ---------- audit and errors ----------

def test_every_export_writes_an_audit_entry(web_db, tmp_path):  # noqa: F811
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    export(client, report_id, "pdf")
    client.get("/logout")
    login(client, "compliance1", "demo-compliance-1")          # any logged-in role may export
    export(client, report_id, "docx", "short")
    rows = query(web_db, "SELECT * FROM audit_log WHERE action = 'export_report' ORDER BY audit_id")
    assert [(r["username"], r["target"]) for r in rows] == [("analyst1", report_id), ("compliance1", report_id)]
    assert "format=pdf kind=full" in rows[0]["details"] and "format=docx kind=short" in rows[1]["details"]
    assert rows[0]["created_at"]


def test_export_errors_are_clear(analyst):
    assert analyst.get("/review/RPT-9999/export?format=pdf").status_code == 404
    report_id = generate(analyst)
    assert analyst.get(f"/review/{report_id}/export?format=xls").status_code == 400


def test_export_needs_login(web_db, tmp_path):  # noqa: F811
    client = client_for(web_db, tmp_path)
    assert "/login" in client.get("/review/RPT-0001/export?format=pdf").headers["Location"]
