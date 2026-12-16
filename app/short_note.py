"""
short_note.py - builds the 2-page investigation note FROM the full report's current text.

    build_short_note(sections, case_data) -> {section_id: {"title", "text", "edited", ...}}

It uses the rules in report_template/short_note_v1.json. It only PICKS and SHORTENS
lines that are already in the full report (checked by Loop A, or written by the
analyst), so the note can never contain a new, unchecked fact. No model is called.

Rules per section (see the JSON file):
  all         keep every line
  first       keep the first N lines (+ lines containing given words)
  key_events  keep lines about a flagged transaction, a key account event
              (password change, new payee, limit change ...) or a failed attempt; max N
  unusual     keep lines about a failed attempt, "data not available", or a device other
              than the first device seen in this case's logs; max N
  ids_only    one line listing the source IDs used in the note (no descriptions)
Sections the analyst edited are kept in full.
"""

import json
from pathlib import Path

from prompt_builder import load_template
from renderer import case_records, parse_lines

RULES_FILE = Path(__file__).resolve().parent.parent / "report_template" / "short_note_v1.json"


def load_note_rules():
    return json.loads(RULES_FILE.read_text(encoding="utf-8"))


def build_short_note(sections, case_data):
    rules = load_note_rules()
    records = case_records(case_data)
    flagged = {t["txn_id"] for t in case_data["transactions"]}
    logs = sorted(case_data["devices_logs"], key=lambda g: (g["event_time"], g["log_id"]))
    usual_device = logs[0]["device_id"] if logs else None

    note, used_ids = {}, []
    for s in load_template()["sections"]:
        sid = s["section_id"]
        section = sections.get(sid, {"title": s["title"], "text": "", "edited": False})
        rule = rules["sections"].get(sid, {"rule": "all"})

        if rule["rule"] == "ids_only":
            continue  # filled at the end, from the IDs the note actually uses
        lines = [ln for ln in section["text"].splitlines() if ln.strip()]
        if not section.get("edited"):
            lines = _apply_rule(lines, rule, records, flagged, set(rules["key_event_types"]), usual_device)
        for statement in parse_lines("\n".join(lines)):
            used_ids.extend(i for i in statement["ids"] if i not in used_ids)
        note[sid] = {**section, "text": "\n".join(lines) or "Nothing to show in the short note - see the full report."}

    for s in load_template()["sections"]:
        if rules["sections"].get(s["section_id"], {}).get("rule") == "ids_only":
            note[s["section_id"]] = {"title": s["title"], "edited": False,
                                     "text": "Sources used in this note: " + (", ".join(sorted(used_ids)) or "none")}
    # Keep the template order.
    return {s["section_id"]: note[s["section_id"]] for s in load_template()["sections"]}


def _apply_rule(lines, rule, records, flagged, key_types, usual_device):
    kind, limit = rule["rule"], rule.get("max_lines", len(lines))
    if kind == "all":
        return lines
    if kind == "first":
        extra_words = rule.get("also_keep_lines_containing", [])
        extras = [ln for ln in lines if any(w in ln for w in extra_words)]
        firsts = [ln for ln in lines if ln not in extras][:limit]
        return [ln for ln in lines if ln in firsts or ln in extras]  # original order
    if kind == "key_events":
        picked = [ln for ln in lines if _is_key_event(ln, records, flagged, key_types)]
    elif kind == "unusual":
        picked = [ln for ln in lines if _is_unusual(ln, records, usual_device)]
    else:
        picked = lines
    if len(picked) > limit:
        return picked[:limit] + [f"({len(picked) - limit} more line(s) in the full report.)"]
    return picked


def _ids(line):
    statements = parse_lines(line)
    return statements[0]["ids"] if statements else []


def _is_key_event(line, records, flagged, key_types):
    for sid in _ids(line):
        r = records.get(sid, {})
        if sid in flagged or r.get("event_type") in key_types or r.get("outcome") == "fail":
            return True
    return False


def _is_unusual(line, records, usual_device):
    if "data not available" in line:
        return True
    for sid in _ids(line):
        r = records.get(sid, {})
        if r.get("outcome") == "fail" or (r.get("device_id") and r.get("device_id") != usual_device):
            return True
    return False
