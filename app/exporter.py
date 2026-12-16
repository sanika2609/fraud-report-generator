"""
exporter.py - exports a report as PDF (reportlab) or Word (python-docx).

    export_report(report_id, fmt, kind, db_path=None, exported_by="")
        fmt:  "pdf" or "docx"
        kind: "full" (the full report) or "short" (the 2-page investigation note)
        -> (file bytes, file name, mimetype)

Both formats use the same content, built once by build_document():
  * the report template's sections, in template order
  * alert ID, report ID and version, customer, generation time, export time, status
  * every statement with its [source IDs]
  * a note on every section the analyst edited ("not re-checked")
  * NOT approved -> "DRAFT - NOT APPROVED" on EVERY page
  * approved     -> no DRAFT mark, and "Approved by <name> (<username>) on <time>"
"""

import io
import json
from datetime import datetime
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from collector import collect_case
from db_setup import get_connection
from renderer import build_sections
from short_note import build_short_note, load_note_rules

DRAFT_MARK = "DRAFT - NOT APPROVED"
FINAL_STATUSES = ("approved", "filed")
MIMETYPES = {"pdf": "application/pdf",
             "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


class ExportError(Exception):
    """A clear reason why a report cannot be exported."""


def export_report(report_id, fmt, kind, db_path=None, exported_by=""):
    if fmt not in MIMETYPES:
        raise ExportError("Format must be 'pdf' or 'docx'.")
    if kind not in ("full", "short"):
        raise ExportError("Kind must be 'full' or 'short'.")
    document = build_document(report_id, kind, db_path, exported_by)
    data = to_pdf(document) if fmt == "pdf" else to_docx(document)
    suffix = "_DRAFT" if document["is_draft"] else ""
    name = f"{document['report_id']}_{document['alert_id']}_{kind}{suffix}.{fmt}"
    return data, name, MIMETYPES[fmt]


def build_document(report_id, kind, db_path=None, exported_by=""):
    """Collect everything both formats need into one plain dictionary."""
    conn = get_connection(db_path)
    conn.row_factory = lambda cur, row: {c[0]: row[i] for i, c in enumerate(cur.description)}
    report = conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
    approver = None
    if report and report["approved_by"]:
        approver = conn.execute("SELECT full_name FROM users WHERE username = ?",
                                (report["approved_by"],)).fetchone()
    conn.close()
    if report is None:
        raise ExportError(f"Report {report_id} was not found.")

    case = collect_case(report["alert_id"], db_path=db_path)  # this alert's data only
    if report["sections_json"]:
        sections = json.loads(report["sections_json"])
    elif report["report_json"]:
        sections = build_sections(json.loads(report["report_json"]), case)
    else:
        raise ExportError(f"Report {report_id} has no draft text to export (status: {report['status']}).")
    if kind == "short":
        sections = build_short_note(sections, case)

    is_draft = report["status"] not in FINAL_STATUSES
    approval = None
    if not is_draft:
        name = approver["full_name"] if approver else report["approved_by"]
        approval = f"Approved by {name} ({report['approved_by']}) on {report['approved_at']}."
        if report["filed_at"]:
            approval += f" Filed on {report['filed_at']}."

    return {
        "report_id": report["report_id"], "alert_id": report["alert_id"], "is_draft": is_draft,
        "title": load_note_rules()["title"] if kind == "short" else "Fraud Investigation Report",
        "meta": [
            ("Alert", f"{case['alert']['alert_id']} ({case['alert']['alert_type']})"),
            ("Report", f"{report['report_id']} version {report['version']}"),
            ("Customer", f"{case['customer']['full_name']} ({case['customer']['customer_id']}), "
                         f"account {case['customer']['account_number']}"),
            ("Generated", report["created_at"]),
            ("Status", report["status"]),
            ("Exported", f"{datetime.now().isoformat(timespec='seconds')} by {exported_by or 'unknown'}"),
        ],
        "sections": [{"title": s["title"], "lines": [ln for ln in s["text"].splitlines() if ln.strip()],
                      "notice": (f"Edited by {s['edited_by']} on {s['edited_at']}: the analyst's own text, "
                                 f"not re-checked by the tally checks.") if s.get("edited") else None}
                     for s in sections.values()],
        "decisions": [d for d in [
            f"Analyst risk rating: {report['final_risk_rating']}" if report["final_risk_rating"] else None,
            f"Analyst action: {report['final_action']}" if report["final_action"] else None] if d],
        "approval": approval,
    }


# ---------- PDF ----------

def to_pdf(document):
    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize, body.leading = 9.5, 12.5

    def every_page(canvas, doc):
        canvas.saveState()
        if document["is_draft"]:
            # Banner at the top and a light diagonal watermark - on EVERY page.
            canvas.setFillColor(colors.HexColor("#b42318"))
            canvas.setFont("Helvetica-Bold", 11)
            canvas.drawCentredString(A4[0] / 2, A4[1] - 12 * mm, DRAFT_MARK)
            canvas.setFillColor(colors.Color(0.85, 0.2, 0.2, alpha=0.12))
            canvas.setFont("Helvetica-Bold", 60)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(45)
            canvas.drawCentredString(0, 0, "DRAFT")
            canvas.rotate(-45)
            canvas.translate(-A4[0] / 2, -A4[1] / 2)
        canvas.setFillColor(colors.grey)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(15 * mm, 10 * mm, f"{document['report_id']} / {document['alert_id']} - dummy data PoC")
        canvas.drawRightString(A4[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    story = [Paragraph(escape(document["title"]), styles["Title"])]
    meta = Table([[Paragraph(f"<b>{escape(k)}</b>", body), Paragraph(escape(str(v)), body)]
                  for k, v in document["meta"]], colWidths=[28 * mm, 150 * mm])
    meta.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.lightgrey),
                              ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [meta, Spacer(1, 4 * mm)]

    for section in document["sections"]:
        story.append(Paragraph(escape(section["title"]), styles["Heading3"]))
        if section["notice"]:
            story.append(Paragraph(f"<i>{escape(section['notice'])}</i>", body))
        for line in section["lines"]:
            story.append(Paragraph(escape(line), body))
    if document["decisions"]:
        story.append(Spacer(1, 3 * mm))
        story += [Paragraph(f"<b>{escape(d)}</b>", body) for d in document["decisions"]]
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"<b>{escape(document['approval'] or DRAFT_MARK + ': nothing in this document may be filed until an analyst approves it.')}</b>", body))

    SimpleDocTemplate(buffer, pagesize=A4, topMargin=20 * mm, bottomMargin=18 * mm, leftMargin=15 * mm,
                      rightMargin=15 * mm, title=document["title"]).build(
        story, onFirstPage=every_page, onLaterPages=every_page)
    return buffer.getvalue()


# ---------- Word ----------

def to_docx(document):
    doc = Document()
    doc.styles["Normal"].font.size = Pt(10)

    if document["is_draft"]:
        # The page header repeats on EVERY page of the Word document.
        header = doc.sections[0].header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = header.add_run(DRAFT_MARK)
        run.bold, run.font.size, run.font.color.rgb = True, Pt(12), RGBColor(0xB4, 0x23, 0x18)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = f"{document['report_id']} / {document['alert_id']} - dummy data PoC"

    doc.add_heading(document["title"], level=0)
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for key, value in document["meta"]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = key, str(value)

    for section in document["sections"]:
        doc.add_heading(section["title"], level=2)
        if section["notice"]:
            doc.add_paragraph().add_run(section["notice"]).italic = True
        for line in section["lines"]:
            doc.add_paragraph(line)
    for decision in document["decisions"]:
        doc.add_paragraph().add_run(decision).bold = True
    doc.add_paragraph().add_run(
        document["approval"] or f"{DRAFT_MARK}: nothing in this document may be filed until an analyst approves it."
    ).bold = True

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
