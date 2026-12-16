"""
test_failure_behaviour.py - Phase 4, group g (tests G-1, G-3, G-4, G-5). No real model is called.

G-1  no internet       -> clear message, status "error", no crash (the real request code is used,
                          aimed at an address where nothing listens)
G-3  invalid JSON      -> recorded as a "format" error, retried, never guessed
G-4  empty source table-> gaps marked "data not available", no crash (on a COPY of the database)
G-5  unknown alert     -> clear error, no report created
(G-2, a bad key sent to the real Gemini, needs internet and is in tests/phase4/run_flow_and_security.py.)

Run:  python -m pytest -v tests/test_failure_behaviour.py   (using the .venv Python)
"""

import shutil
import sqlite3

import model_client
from collector import DATA_NOT_AVAILABLE, collect_case
from fake_model import make_fake_model, make_sequence_model
from loop import run_report_loop


def test_G1_no_internet_gives_clear_message_and_no_crash(test_db, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("MODEL_PROVIDER=gemini\nGEMINI_API_KEY=fake-key-for-test\nGEMINI_MODEL=test-model\n"
                   "MODEL_TIMEOUT_SECONDS=5\n")
    monkeypatch.setattr(model_client, "ENV_FILE", env)                  # never the real .env
    monkeypatch.setattr(model_client, "GEMINI_URL", "http://127.0.0.1:9/{model}")  # nothing listens here
    monkeypatch.setattr(model_client, "RETRY_WAITS_SECONDS", (0, 0))    # F-17 retries, without real waiting
    for name in ["MODEL_PROVIDER", "GEMINI_API_KEY", "GEMINI_MODEL", "MODEL_TIMEOUT_SECONDS", "GEMINI_FALLBACK_MODEL"]:
        monkeypatch.delenv(name, raising=False)

    result = run_report_loop("A-1001", model_call=None, db_path=test_db, runs_dir=tmp_path)  # REAL model path
    assert result["status"] == "error"
    assert "Could not reach Gemini. Check your internet connection." in result["errors"][0]["message"]
    assert "fake-key-for-test" not in str(result)
    assert len(result["attempts"]) == 1                                 # stopped at once, no retries


def test_G3_invalid_json_is_never_guessed(test_db, tmp_path):
    count = lambda sql: sqlite3.connect(test_db).execute(sql).fetchone()[0]
    reports_before = count("SELECT COUNT(*) FROM reports")
    orphans_before = count("SELECT COUNT(*) FROM loop_runs WHERE report_id IS NULL AND alert_id = 'A-1002'")
    model = make_sequence_model(["Sorry, I cannot do that.", "{broken json", "still not json"])
    result = run_report_loop("A-1002", model_call=model, db_path=test_db, runs_dir=tmp_path)
    # Step 8A: no readable reply in 3 tries -> a failed run ("error"), and no empty report is kept.
    assert result["status"] == "error" and result["report_id"] is None
    assert [a["failed_checks"] for a in result["attempts"]] == [["format"]] * 3
    assert result["final_report"] is None                               # nothing was invented
    assert count("SELECT COUNT(*) FROM reports") == reports_before
    assert count("SELECT COUNT(*) FROM loop_runs WHERE report_id IS NULL AND alert_id = 'A-1002'") == orphans_before + 3


def _copy_without(test_db, tmp_path, sql):
    db = tmp_path / "copy.db"
    shutil.copy(test_db, db)
    conn = sqlite3.connect(db)
    conn.execute(sql)
    conn.commit()
    conn.close()
    return db


def test_G4a_empty_log_table_for_a_case(test_db, tmp_path):
    db = _copy_without(test_db, tmp_path, "DELETE FROM devices_logs WHERE alert_id = 'A-1001'")
    case = collect_case("A-1001", db_path=db)
    assert case["ok"] and case["devices_logs"] == []
    gaps = {(g["source_id"], g["field"]) for g in case["data_gaps"]}
    assert ("A-1001", "devices_logs") in gaps
    assert all(t["matching_log_id"] == DATA_NOT_AVAILABLE for t in case["transactions"])  # nothing invented
    result = run_report_loop("A-1001", model_call=make_fake_model(case), db_path=db, runs_dir=tmp_path)
    assert result["status"] in ("passed", "needs_manual_attention")    # no crash; outcome recorded


def test_G4b_empty_kyc_table_for_a_case(test_db, tmp_path):
    db = _copy_without(test_db, tmp_path, "DELETE FROM kyc_aml WHERE alert_id = 'A-1001'")
    case = collect_case("A-1001", db_path=db)
    assert case["ok"] and case["kyc_aml"] == []
    assert ("A-1001", "kyc_aml") in {(g["source_id"], g["field"]) for g in case["data_gaps"]}
    result = run_report_loop("A-1001", model_call=make_fake_model(case), db_path=db, runs_dir=tmp_path)
    assert result["status"] in ("passed", "needs_manual_attention")    # no crash; outcome recorded
    print("G-4b outcome:", result["status"], result["failed_checks"])


def test_G5_unknown_alert(test_db, tmp_path):
    result = run_report_loop("A-9999", model_call=make_sequence_model(["{}"]), db_path=test_db, runs_dir=tmp_path)
    assert result["status"] == "error" and "Alert A-9999 was not found." in result["error"]
    conn = sqlite3.connect(test_db)
    assert conn.execute("SELECT COUNT(*) FROM reports WHERE alert_id = 'A-9999'").fetchone()[0] == 0
    conn.close()
