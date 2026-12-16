"""
loop.py - the report check loop (Loop A): draft -> check -> fix -> check ... (max 3 tries).

Main function:  run_report_loop(alert_id)

    attempt 1: the model drafts the report (prompts/report_prompt.txt)
               -> run_all_checks
    no errors  -> status "passed" (the report is saved as a DRAFT for the analyst)
    errors     -> attempt 2: send the exact errors + previous report back (prompts/fix_prompt.txt)
               -> run_all_checks -> ... up to MAX_ATTEMPTS
    still errors after the last try -> status "needs_manual_attention", errors kept.
    model unreachable, or no readable reply in any try -> status "error", and NO report row is kept
    (Step 8A); the attempts stay in loop_runs (with an empty report_id) and in runs/.
    We NEVER guess or force a pass.

Every attempt is logged in the loop_runs table, and its files are saved in
runs/<alert_id>/<date-time>/attempt_N/ (prompt, raw reply, claims, check results).
"""

import copy
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The checks live in their own folder (checks/), apart from the app code.
# This line tells Python to also look in that folder when we write "import report_checks".
sys.path.insert(0, str(PROJECT_ROOT / "checks"))

from report_checks import CHECK_NAMES, failed_check_names, format_errors, run_all_checks  # noqa: E402

from collector import collect_case  # noqa: E402
from db_setup import get_connection  # noqa: E402
from generator import call_model_and_parse, model_info, new_run_dir  # noqa: E402
from model_client import last_model_used  # noqa: E402
from prompt_builder import FIX_PROMPT_VERSION, PROMPT_VERSION, build_fix_prompt, build_prompt, load_template  # noqa: E402
from timeline import build_timeline  # noqa: E402
from vector_store import guidance_for_case  # noqa: E402

MAX_ATTEMPTS = 3


def run_report_loop(alert_id, model_call=None, db_path=None, runs_dir=None, tamper=False, on_attempt=None):
    """Run the check loop for one alert.

    model_call: None = the real model (model_client.generate_text); tests/demos pass a fake.
    tamper:     True = after attempt 1, change one number on purpose (to prove the checks work).
    on_attempt: optional function called after each attempt (run_loop.py uses it to print live).

    Returns {"status": "passed" | "needs_manual_attention" | "error", "report_id", "alert_id",
             "attempts": [...], "final_report", "errors", "failed_checks", "run_dir"}
    """
    case = collect_case(alert_id, db_path=db_path)
    if not case["ok"]:
        return {"status": "error", "error": case["error"], "alert_id": str(alert_id).upper(), "attempts": []}

    alert_id = case["alert_id"]
    timeline = build_timeline(case)
    model_name = model_info(model_call)["model"]
    report_id = _create_report_row(db_path, alert_id)
    run_dir = new_run_dir(runs_dir, alert_id)
    # Step 9: guidance (guidelines / past reports) for WORDING only. Fetched once, used in every attempt.
    guidance = guidance_for_case(case)
    (run_dir / "guidance.json").write_text(json.dumps(guidance, indent=2, ensure_ascii=False), encoding="utf-8")

    attempts = []
    report, errors, previous_text = None, [], ""
    for attempt_no in range(1, MAX_ATTEMPTS + 1):
        started, clock = _now(), time.monotonic()
        attempt_dir = run_dir / f"attempt_{attempt_no}"

        # 1. Build the prompt: first a normal draft, after that a "please fix" prompt.
        if attempt_no == 1:
            prompt, prompt_version = build_prompt(case, timeline, guidance), PROMPT_VERSION
        else:
            prompt = build_fix_prompt(case, timeline, previous_text, format_errors(errors), guidance)
            prompt_version = FIX_PROMPT_VERSION

        # 2. Call the model and read the JSON.
        report, parse_error, kind, raw = call_model_and_parse(prompt, model_call, attempt_dir)
        tamper_note = None
        # F-16: record the model that really answered (the backup model if the main one was busy).
        used_model = (last_model_used() or model_name) if model_call is None else model_name

        if kind == "model_error":
            # Bad key, no internet, rate limit ...: retrying will not help, so stop now.
            errors = [{"check": "model", "claim_id": None, "message": parse_error}]
            info = _log_attempt(db_path, report_id, alert_id, attempt_no, errors, used_model, prompt_version,
                                "model_error", started, clock, attempt_dir, checks_ran=False)
            attempts.append(info)
            if on_attempt:
                on_attempt(info)
            # Step 8A: no empty report is kept. The attempt stays in loop_runs, runs/ and the audit log.
            _discard_report_row(db_path, report_id)
            return _result("error", None, alert_id, attempts, None, errors, run_dir)

        if kind == "invalid_json":
            # Not readable: counts as a failed attempt; the raw reply is sent back to be fixed.
            errors = [{"check": "format", "claim_id": None, "message": parse_error}]
            previous_text = raw or ""
        else:
            if tamper and attempt_no == 1:
                report, tamper_note = tamper_one_number(report)
                (attempt_dir / "claims_tampered.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            # 3. Run every check (plain code, no model).
            errors = run_all_checks(report, case, db_path)
            previous_text = json.dumps(report, indent=2, ensure_ascii=False)

        # 4. Decide: passed / retry / needs manual attention.
        if not errors:
            result = "passed"
        elif attempt_no < MAX_ATTEMPTS:
            result = "retry"
        else:
            result = "needs_manual_attention"

        info = _log_attempt(db_path, report_id, alert_id, attempt_no, errors, used_model, prompt_version,
                            result, started, clock, attempt_dir, checks_ran=kind == "parsed")
        info["tamper_note"] = tamper_note
        attempts.append(info)
        if on_attempt:
            on_attempt(info)
        if result == "passed":
            break

    # The last report the model gave (None if its last reply was not valid JSON).
    if report is None:
        # Step 8A: not one readable reply in all tries -> there is nothing for a person to review.
        # Treat it as a failed run: no empty report is kept (the attempts stay in loop_runs and runs/).
        _discard_report_row(db_path, report_id)
        return _result("error", None, alert_id, attempts, None, errors, run_dir)
    status = "passed" if not errors else "needs_manual_attention"
    _finish_report_row(db_path, report_id, "draft" if status == "passed" else "needs_manual_attention", report)
    return _result(status, report_id, alert_id, attempts, report, errors, run_dir)


def tamper_one_number(report):
    """TEST MODE: change one amount (or count) on purpose. Returns (changed copy, description)."""
    changed = copy.deepcopy(report)
    for kind, change in [("amount", 10000), ("count", 1)]:
        for section in changed.get("sections", []):
            for claim in section.get("claims", []):
                if claim.get("type") != kind:
                    continue
                if kind == "amount" and isinstance(claim.get("value"), dict):
                    old = claim["value"].get("amount")
                    if isinstance(old, (int, float)):
                        claim["value"]["amount"] = round(old + change, 2)
                        return changed, (f"TAMPERED on purpose: {claim['claim_id']} amount changed from "
                                         f"{old:,.2f} to {old + change:,.2f}")
                if kind == "count" and isinstance(claim.get("value"), int):
                    old = claim["value"]
                    claim["value"] = old + change
                    return changed, f"TAMPERED on purpose: {claim['claim_id']} count changed from {old} to {old + change}"
    return changed, "TAMPER: no amount or count claim found, nothing changed"


# ---------- database helpers ----------

def _create_report_row(db_path, alert_id):
    """Create the reports row (status 'generating') and return its new ID, e.g. RPT-0003."""
    conn = get_connection(db_path)
    last = conn.execute("SELECT MAX(CAST(SUBSTR(report_id, 5) AS INTEGER)) FROM reports").fetchone()[0] or 0
    report_id = f"RPT-{last + 1:04d}"
    now = _now()
    conn.execute(
        "INSERT INTO reports (report_id, alert_id, version, report_type, status, template_version, "
        "prompt_version, created_at, updated_at) VALUES (?, ?, 1, 'full', 'generating', ?, ?, ?, ?)",
        (report_id, alert_id, load_template()["template_version"], PROMPT_VERSION, now, now))
    conn.commit()
    conn.close()
    return report_id


def _finish_report_row(db_path, report_id, status, report):
    """Save the final status and the last report JSON (draft / needs_manual_attention / error)."""
    conn = get_connection(db_path)
    conn.execute("UPDATE reports SET status = ?, report_json = ?, updated_at = ? WHERE report_id = ?",
                 (status, json.dumps(report, ensure_ascii=False) if report is not None else None,
                  _now(), report_id))
    conn.commit()
    conn.close()


def _discard_report_row(db_path, report_id):
    """Step 8A: a run that produced no readable report keeps NO report row.
    Its attempts stay in loop_runs (report_id set to empty, alert_id kept) as evidence of what happened."""
    conn = get_connection(db_path)
    conn.execute("UPDATE loop_runs SET report_id = NULL WHERE report_id = ?", (report_id,))
    conn.execute("DELETE FROM reports WHERE report_id = ?", (report_id,))
    conn.commit()
    conn.close()


def _log_attempt(db_path, report_id, alert_id, attempt_no, errors, model_name, prompt_version,
                 result, started, clock, attempt_dir, checks_ran):
    """Save one attempt in loop_runs (and checks.json in the attempt folder). Returns its summary."""
    failed = failed_check_names(errors)                      # e.g. ["format"] for an unreadable reply
    # The pass/fail counts only make sense when all checks really ran.
    checks_failed = len(failed) if checks_ran else None
    checks_passed = len(CHECK_NAMES) - len(failed) if checks_ran else None
    duration = round(time.monotonic() - clock, 3)
    finished = _now()

    conn = get_connection(db_path)
    conn.execute(
        "INSERT INTO loop_runs (report_id, alert_id, attempt_no, checks_passed, checks_failed, errors_json, "
        "model_name, prompt_version, result, started_at, finished_at, duration_seconds) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (report_id, alert_id, attempt_no, checks_passed, checks_failed, json.dumps(errors, ensure_ascii=False),
         model_name, prompt_version, result, started, finished, duration))
    conn.commit()
    conn.close()

    info = {"attempt_no": attempt_no, "result": result, "errors": errors, "failed_checks": failed,
            "checks_passed": checks_passed, "checks_failed": checks_failed, "duration_seconds": duration,
            "prompt_version": prompt_version}
    attempt_dir.mkdir(parents=True, exist_ok=True)
    (attempt_dir / "checks.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return info


def _result(status, report_id, alert_id, attempts, final_report, errors, run_dir):
    return {"status": status, "report_id": report_id, "alert_id": alert_id, "attempts": attempts,
            "final_report": final_report, "errors": errors, "failed_checks": failed_check_names(errors),
            "run_dir": str(run_dir)}


def _now():
    return datetime.now().isoformat(timespec="seconds")
