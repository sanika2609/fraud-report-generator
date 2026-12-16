"""
test_loop.py - tests for the report check loop (app/loop.py) using FAKE models only.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import copy
import json
import sqlite3

from collector import collect_case
from fake_model import build_correct_report, make_fake_model, make_sequence_model
from loop import MAX_ATTEMPTS, run_report_loop
from model_client import ModelError


def correct_and_wrong(alert_id, test_db):
    """A correct report and a copy with one wrong total."""
    case = collect_case(alert_id, db_path=test_db)
    good = build_correct_report(case)
    wrong = copy.deepcopy(good)
    total = next(c for s in wrong["sections"] for c in s["claims"] if c["type"] == "amount")
    total["value"]["amount"] += 10000
    return good, wrong


def loop_rows(test_db, report_id):
    conn = sqlite3.connect(test_db)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM loop_runs WHERE report_id = ? ORDER BY attempt_no", (report_id,))]
    conn.close()
    return rows


def report_row(test_db, report_id):
    conn = sqlite3.connect(test_db)
    conn.row_factory = sqlite3.Row
    row = dict(conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone())
    conn.close()
    return row


def run(alert_id, model, test_db, tmp_path, **kwargs):
    return run_report_loop(alert_id, model_call=model, db_path=test_db, runs_dir=tmp_path, **kwargs)


# ---------- the main loop paths ----------

def test_correct_first_time_passes_in_one_attempt(test_db, tmp_path):
    good, _ = correct_and_wrong("A-1002", test_db)
    result = run("A-1002", make_sequence_model([good]), test_db, tmp_path)
    assert result["status"] == "passed"
    assert len(result["attempts"]) == 1
    assert report_row(test_db, result["report_id"])["status"] == "draft"


def test_wrong_total_fixed_on_attempt_2_passes(test_db, tmp_path):
    good, wrong = correct_and_wrong("A-1001", test_db)
    model = make_sequence_model([wrong, good])
    result = run("A-1001", model, test_db, tmp_path)

    assert result["status"] == "passed"
    assert [a["result"] for a in result["attempts"]] == ["retry", "passed"]
    assert result["attempts"][0]["failed_checks"] == ["numbers_match"]
    assert "Total wrong" in result["attempts"][0]["errors"][0]["message"]
    # The 2nd prompt was a FIX prompt that contained the exact error and the previous report.
    fix_prompt = model.prompts[1]
    assert "Fix ONLY the claims and parts named in the errors" in fix_prompt
    assert result["attempts"][0]["errors"][0]["message"] in fix_prompt
    assert '"claim_id": "C6"' in fix_prompt


def test_never_fixed_stops_after_3_with_needs_manual_attention(test_db, tmp_path):
    _, wrong = correct_and_wrong("A-1001", test_db)
    model = make_sequence_model([wrong])            # always gives the same wrong report
    result = run("A-1001", model, test_db, tmp_path)

    assert result["status"] == "needs_manual_attention"
    assert len(result["attempts"]) == MAX_ATTEMPTS == 3
    assert len(model.prompts) == 3                  # no 4th try
    assert [a["result"] for a in result["attempts"]] == ["retry", "retry", "needs_manual_attention"]
    assert result["failed_checks"] == ["numbers_match"]  # the failed checks are kept
    row = report_row(test_db, result["report_id"])
    assert row["status"] == "needs_manual_attention"
    assert row["approved_at"] is None                # nothing was forced through


def test_invalid_json_counts_as_failed_attempt_then_fixed(test_db, tmp_path):
    good, _ = correct_and_wrong("A-1004", test_db)
    model = make_sequence_model(["Sorry, here is the report: {not json", good])
    result = run("A-1004", model, test_db, tmp_path)
    assert result["status"] == "passed"
    assert result["attempts"][0]["failed_checks"] == ["format"]
    assert "Sorry, here is the report" in model.prompts[1]   # the raw reply was sent back


def test_model_error_stops_immediately(test_db, tmp_path):
    def broken_model(prompt):
        raise ModelError("Gemini rejected the API key. Check GEMINI_API_KEY in .env.")
    count = lambda sql: sqlite3.connect(test_db).execute(sql).fetchone()[0]
    reports_before = count("SELECT COUNT(*) FROM reports")
    orphans_before = count("SELECT COUNT(*) FROM loop_runs WHERE report_id IS NULL AND result = 'model_error'")
    result = run("A-1001", broken_model, test_db, tmp_path)
    assert result["status"] == "error"
    assert len(result["attempts"]) == 1
    assert "rejected the API key" in result["errors"][0]["message"]
    # Step 8A: a failed run keeps NO (empty) report; the attempt itself is still logged for the alert.
    assert result["report_id"] is None
    assert count("SELECT COUNT(*) FROM reports") == reports_before
    assert count("SELECT COUNT(*) FROM loop_runs WHERE report_id IS NULL AND result = 'model_error'") == orphans_before + 1


# ---------- broken dummy cases end to end ----------

def test_lookalike_case_fails_when_other_customers_record_is_cited(test_db, tmp_path):
    good, _ = correct_and_wrong("A-1008", test_db)
    bad = copy.deepcopy(good)
    claim = next(c for s in bad["sections"] if s["section_id"] == "transaction_timeline"
                 for c in s["claims"] if c["type"] == "amount")
    claim["source_ids"] = ["TXN-0305"]              # A-1003's transaction
    result = run("A-1008", make_sequence_model([bad]), test_db, tmp_path)
    assert result["status"] == "needs_manual_attention"
    assert "same_case_only" in result["failed_checks"]
    assert any("TXN-0305 belongs to alert A-1003" in e["message"] for e in result["errors"])


def test_missing_data_case_does_not_pass_with_invented_value(test_db, tmp_path):
    good, _ = correct_and_wrong("A-1006", test_db)
    bad = copy.deepcopy(good)
    kyc = next(c for s in bad["sections"] for c in s["claims"]
               if c["type"] == "identity" and c["value"]["field"] == "kyc_last_updated")
    kyc["value"]["value"] = "2025-01-01"
    kyc["text"] = "The KYC last update date is 2025-01-01."
    result = run("A-1006", make_sequence_model([bad]), test_db, tmp_path)
    assert result["status"] != "passed"


# ---------- logging ----------

def test_every_attempt_is_saved_in_loop_runs(test_db, tmp_path):
    good, wrong = correct_and_wrong("A-1005", test_db)
    result = run("A-1005", make_sequence_model([wrong, wrong, good]), test_db, tmp_path)
    rows = loop_rows(test_db, result["report_id"])

    assert result["status"] == "passed"
    assert [r["attempt_no"] for r in rows] == [1, 2, 3]
    assert [r["result"] for r in rows] == ["retry", "retry", "passed"]
    for row in rows:
        assert row["alert_id"] == "A-1005"
        assert row["duration_seconds"] is not None and row["started_at"] and row["finished_at"]
        assert isinstance(json.loads(row["errors_json"]), list)
    assert rows[0]["checks_failed"] == 1 and rows[2]["checks_failed"] == 0
    assert rows[0]["prompt_version"] != rows[1]["prompt_version"]   # draft prompt, then fix prompt
    assert "Total wrong" in rows[0]["errors_json"]


def test_attempt_files_are_saved(test_db, tmp_path):
    good, wrong = correct_and_wrong("A-1001", test_db)
    result = run("A-1001", make_sequence_model([wrong, good]), test_db, tmp_path)
    from pathlib import Path
    run_dir = Path(result["run_dir"])
    # Step 9: guidance.json records which guidance (if any) the run used.
    assert sorted(p.name for p in run_dir.iterdir()) == ["attempt_1", "attempt_2", "guidance.json"]
    assert sorted(p.name for p in (run_dir / "attempt_1").iterdir()) == \
        ["checks.json", "claims.json", "prompt.txt", "raw_reply.txt"]


# ---------- tamper mode ----------

def test_tamper_mode_is_caught_and_fixed(test_db, tmp_path):
    case = collect_case("A-1007", db_path=test_db)
    result = run("A-1007", make_fake_model(case), test_db, tmp_path, tamper=True)
    assert result["status"] == "passed"
    assert len(result["attempts"]) == 2
    assert result["attempts"][0]["tamper_note"].startswith("TAMPERED on purpose")
    assert result["attempts"][0]["failed_checks"] == ["numbers_match"]


def test_unknown_alert_gives_error_and_no_report(test_db, tmp_path):
    result = run("A-9999", make_sequence_model(["{}"]), test_db, tmp_path)
    assert result["status"] == "error" and "not found" in result["error"]
