"""
renderer.py - turns the checked claims into readable report text, section by section.

    build_sections(report_json, case_data) -> {section_id: {"title", "text", "edited", ...}}
        Each section's text is one statement per line, ending with its source IDs:
        "On 2026-11-28 at 09:25, 20,000.00 INR was debited via UPI to Kiran Traders. [TXN-0105]"
        This text is what the analyst sees and can edit.

    render_report_html(...) -> the report as HTML, using the layout file
        report_template/report_full_v1.html (change the look there, not in this code).

The section list and order come from report_template/full_report_v1.json.
"""

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from prompt_builder import load_template

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAYOUT_DIR = PROJECT_ROOT / "report_template"
LAYOUT_FILE = "report_full_v1.html"

ID = r"[A-Z]{1,4}-\d{3,4}"
# A line that ends with "[ID, ID, ...]"
LINE_WITH_IDS = re.compile(rf"^(?P<text>.*?)\s*\[(?P<ids>{ID}(?:\s*,\s*{ID})*)\]\s*$")

_layouts = Environment(loader=FileSystemLoader(LAYOUT_DIR), autoescape=select_autoescape(["html"]))


def build_sections(report_json, case_data):
    """Build the first (unedited) text of every template section from the model's claims."""
    template = load_template()
    claims = {s.get("section_id"): s.get("claims") or [] for s in (report_json or {}).get("sections", [])
              if isinstance(s, dict)}
    suggestions = (report_json or {}).get("suggestions") or {}

    sections = {}
    for s in template["sections"]:
        sid = s["section_id"]
        if sid == "recommended_action":
            lines = [f"Suggested action (model suggestion - the analyst decides): "
                     f"{suggestions.get('recommended_action', 'none given')}.",
                     f"Reason given: {suggestions.get('reason', 'none given')}"]
        elif sid == "evidence_references":
            lines = evidence_lines(report_json, case_data)
        else:
            lines = [statement_line(c) for c in claims.get(sid, []) if isinstance(c, dict)]
            if sid == "findings_risk_rating":
                lines.append(f"Suggested risk rating (model suggestion - the analyst decides): "
                             f"{suggestions.get('risk_rating', 'none given')}.")
        sections[sid] = {"title": s["title"], "text": "\n".join(lines) or "No statements in this section.",
                         "edited": False, "edited_by": None, "edited_at": None, "recheck": None}
    return sections


def statement_line(claim):
    ids = claim.get("source_ids") or []
    return f"{claim.get('text', '')} [{', '.join(ids)}]" if ids else str(claim.get("text", ""))


def evidence_lines(report_json, case_data):
    """Section 8, built by code: every cited source ID with a one-line description."""
    records = case_records(case_data)
    cited = []
    for section in (report_json or {}).get("sections", []):
        for claim in section.get("claims") or []:
            for sid in claim.get("source_ids") or []:
                if sid not in cited:
                    cited.append(sid)
    lines = [describe_record(sid, records.get(sid)) for sid in sorted(cited)]
    # Step 9: guidance the model followed for wording. Listed separately - it is NOT evidence.
    guidance = sorted({g for section in (report_json or {}).get("sections", [])
                       for claim in section.get("claims") or [] for g in claim.get("guidance_ids") or []})
    if guidance:
        lines.append("Guidance referred to (wording and structure only, not evidence): " + ", ".join(guidance))
    return lines or ["No sources cited."]


def describe_record(sid, r):
    if r is None:
        return f"{sid}: not found in this case's data."
    if sid.startswith("TXN-"):
        return (f"Transaction {r['txn_time']}: {r['amount']:,.2f} {r['currency']} {r['direction']} via "
                f"{r['channel']}, {r['counterparty_name']} [{sid}]")
    if sid.startswith("LOG-"):
        return (f"Log event {r['event_time']}: {r['event_type']} on {r['device_id']} in {r['location_city']} "
                f"({r['outcome']}) [{sid}]")
    if sid.startswith("KYC-"):
        return f"KYC/AML record checked {r['checked_at']}: status {r['kyc_status']} [{sid}]"
    if sid.startswith("CUS-"):
        return f"Customer record: {r['full_name']}, account {r['account_number']} [{sid}]"
    return f"Alert record: {r.get('alert_type')}, raised {r.get('raised_at')} [{sid}]"


def case_records(case_data):
    """All records of one case by ID (alert, customer, KYC, transactions, logs, earlier alerts)."""
    records = {case_data["alert_id"]: case_data["alert"], case_data["customer"]["customer_id"]: case_data["customer"]}
    for k in case_data["kyc_aml"]:
        records[k["kyc_id"]] = k
    for t in case_data["transactions"] + case_data["other_transactions"]:
        records[t["txn_id"]] = t
    for g in case_data["devices_logs"]:
        records[g["log_id"]] = g
    for a in case_data["earlier_alerts"]:
        records[a["alert_id"]] = a
    return records


def parse_lines(text):
    """Split a section's text into statements: [{"text": "...", "ids": ["TXN-0105", ...]}, ...]."""
    statements = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        match = LINE_WITH_IDS.match(line.strip())
        if match:
            statements.append({"text": match["text"], "ids": [i.strip() for i in match["ids"].split(",")]})
        else:
            statements.append({"text": line.strip(), "ids": []})
    return statements


def render_report_html(report_row, sections, case_data):
    """Render the report with the layout file. Returns HTML text."""
    template = load_template()
    ordered = []
    for s in template["sections"]:
        section = sections.get(s["section_id"], {})
        ordered.append({**section, "section_id": s["section_id"], "title": s["title"],
                        "statements": parse_lines(section.get("text", ""))})
    is_final = report_row["status"] in ("approved", "filed")
    return _layouts.get_template(LAYOUT_FILE).render(
        report=report_row, sections=ordered, alert=case_data["alert"], customer=case_data["customer"],
        is_draft=not is_final)
