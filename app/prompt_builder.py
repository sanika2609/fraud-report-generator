"""
prompt_builder.py - builds the text we send to the model.

The instructions live in prompts/report_prompt.txt (plain text, easy to improve).
The report sections live in report_template/full_report_v1.json.
This file only fills the {{SLOTS}} in the prompt with the template and the case data.
"""

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = PROJECT_ROOT / "prompts" / "report_prompt.txt"
TEMPLATE_FILE = PROJECT_ROOT / "report_template" / "full_report_v1.json"

FIX_PROMPT_FILE = PROJECT_ROOT / "prompts" / "fix_prompt.txt"

PROMPT_VERSION = "v3"  # change this whenever report_prompt.txt is changed (v3: GUIDANCE part, Step 9)
FIX_PROMPT_VERSION = "fix-v1"  # change this whenever fix_prompt.txt is changed

MAX_PREVIOUS_REPLY_CHARS = 30000  # an invalid reply is cut to this length before sending it back


def load_template():
    """Read the report template (sections, risk ratings, action list)."""
    return json.loads(TEMPLATE_FILE.read_text(encoding="utf-8"))


def format_guidance(guidance):
    """The GUIDANCE part of the prompt: each chunk with its document ID, or a clear 'none' line."""
    chunks = (guidance or {}).get("chunks") or []
    if not chunks:
        return "No guidance available for this run. Follow the rules above."
    lines = ["These extracts are for wording, structure and reporting rules ONLY. They are NOT evidence.",
             "Never cite them in source_ids. Past reports (PR-..) show style only: never copy their names,",
             "amounts, accounts, dates or facts.", ""]
    for c in chunks:
        lines.append(f"[{c['doc_id']} | {c['doc_type']} | {c['title']} | chunk {c['chunk_no']}]")
        lines.append(c["text"])
        lines.append("")
    return "\n".join(lines).strip()


def build_prompt(case_data, timeline, guidance=None):
    """Return the full prompt text for one case.

    case_data: the dictionary from collector.collect_case()
    timeline:  the list from timeline.build_timeline()
    guidance:  the result of vector_store.guidance_for_case() (optional; None = no guidance)
    """
    template = load_template()
    prompt = PROMPT_FILE.read_text(encoding="utf-8")

    sections = "\n".join(
        f'- "{s["section_id"]}"  ({s["title"]}; written by: {s["written_by"]}): {s["what_to_include"]}'
        for s in template["sections"])
    actions = "\n".join(f'- "{a}"' for a in template["recommended_actions"])

    # Send the case without the internal "ok" flag. Keys stay in a fixed order.
    case_for_model = {k: v for k, v in case_data.items() if k != "ok"}

    slots = {
        "{{ALERT_ID}}": case_data["alert_id"],
        "{{TEMPLATE_VERSION}}": template["template_version"],
        "{{SECTIONS}}": sections,
        "{{ACTIONS}}": actions,
        "{{RISK_RATINGS}}": " | ".join(template["risk_ratings"]),
        "{{GUIDANCE}}": format_guidance(guidance),
        "{{CASE_DATA}}": json.dumps(case_for_model, indent=2, ensure_ascii=False),
        # One timeline event per line keeps the prompt short but readable.
        "{{TIMELINE}}": "[\n" + ",\n".join(json.dumps(e, ensure_ascii=False) for e in timeline) + "\n]",
    }
    for slot, value in slots.items():
        prompt = prompt.replace(slot, value)
    return prompt


def build_fix_prompt(case_data, timeline, previous_report_text, error_lines, guidance=None):
    """Return the prompt that asks the model to fix only the failing claims.

    previous_report_text: the model's previous reply (JSON text, or raw text if it was not valid JSON)
    error_lines:          the exact check errors, one per line
    """
    fix = FIX_PROMPT_FILE.read_text(encoding="utf-8")
    slots = {
        "{{ALERT_ID}}": case_data["alert_id"],
        "{{ERRORS}}": error_lines,
        "{{PREVIOUS_REPORT}}": previous_report_text[:MAX_PREVIOUS_REPLY_CHARS],
        "{{ORIGINAL_PROMPT}}": build_prompt(case_data, timeline, guidance),  # filled last: it has its own slots
    }
    for slot, value in slots.items():
        fix = fix.replace(slot, value)
    return fix
