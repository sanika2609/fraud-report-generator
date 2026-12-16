"""
test_metrics.py - metrics from a small, hand-made set of rows whose right answers we know,
"no data yet" on an empty database, and who may open the metrics page.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import json
import sqlite3

from db_setup import create_tables, get_connection
from metrics import NO_DATA, calculate_metrics
from test_web import client_for, login, web_db  # noqa: F401  (web_db is a pytest fixture)


def err(*checks):
    return json.dumps([{"check": c, "claim_id": "C1", "message": "x"} for c in checks])


def add_rows(db):
    """5 made-up reports. The right answers are worked out by hand in the test below."""
    conn = sqlite3.connect(db)
    reports = [  # report_id, alert_id, status, created_at
        ("RPT-0001", "A-1001", "approved", "2026-12-01T10:00:00"),
        ("RPT-0002", "A-1002", "rejected", "2026-12-01T11:00:00"),
        ("RPT-0003", "A-1003", "needs_manual_attention", "2026-12-01T12:00:00"),
        ("RPT-0004", "A-1004", "error", "2026-12-01T13:00:00"),
        ("RPT-0005", "A-1005", "in_review", "2026-12-01T14:00:00"),
    ]
    for rid, aid, status, created in reports:
        conn.execute("INSERT INTO reports (report_id, alert_id, report_type, status, created_at) "
                     "VALUES (?, ?, 'full', ?, ?)", (rid, aid, status, created))
    runs = [  # report_id, attempt, result, errors, finished_at
        ("RPT-0001", 1, "passed", err(), "2026-12-01T10:00:20"),                                    # 20 s
        ("RPT-0002", 1, "retry", err("numbers_match", "numbers_match", "dates_times_match"), "2026-12-01T11:00:30"),
        ("RPT-0002", 2, "passed", err(), "2026-12-01T11:01:00"),                                    # 60 s
        ("RPT-0003", 1, "retry", err("numbers_match"), "2026-12-01T12:00:40"),
        ("RPT-0003", 2, "retry", err("numbers_match", "same_case_only"), "2026-12-01T12:01:20"),
        ("RPT-0003", 3, "needs_manual_attention", err("numbers_match"), "2026-12-01T12:02:00"),     # 120 s
        ("RPT-0004", 1, "model_error", json.dumps([{"check": "model", "claim_id": None, "message": "no key"}]),
         "2026-12-01T13:00:01"),
        ("RPT-0005", 1, "passed", err(), "2026-12-01T14:00:40"),                                    # 40 s
    ]
    for rid, n, result, errors, finished in runs:
        conn.execute("INSERT INTO loop_runs (report_id, alert_id, attempt_no, errors_json, result, finished_at) "
                     "VALUES (?, 'A-1001', ?, ?, ?, ?)", (rid, n, errors, result, finished))
    feedback = [  # report_id, section
        ("RPT-0005", "case_summary"), ("RPT-0005", "transaction_timeline"),
        ("RPT-0001", "transaction_timeline"), ("RPT-0002", "whole_report"),  # the last one is a rejection
    ]
    for rid, section in feedback:
        conn.execute("INSERT INTO analyst_feedback (report_id, alert_id, section, category) "
                     "VALUES (?, 'A-1001', ?, 'wording')", (rid, section))
    conn.commit()
    conn.close()


def test_metrics_from_known_rows(web_db):  # noqa: F811
    add_rows(web_db)
    m = calculate_metrics(web_db)

    # RPT-0004 stopped with a model error: no checks ran, so it is left out of the check numbers.
    assert m["reports_checked"] == 4 and m["model_error_reports"] == 1
    # First attempt failed for RPT-0002 and RPT-0003 -> 2 of 4.
    assert m["first_time_failure"] == {"count": 2, "of": 4, "rate": 0.5}
    # Tries: 1 + 2 + 3 + 1 = 7 over 4 reports = 1.75; one report ended as needs manual attention.
    assert m["tries"]["average"] == 1.75 and m["tries"]["total_attempts"] == 7
    assert m["tries"]["needs_manual_attention"] == {"count": 1, "of": 4, "rate": 0.25}
    # numbers_match failed in 4 attempts (counted once per attempt, not per error).
    rows = {r["check"]: r["failed_attempts"] for r in m["check_failures"]["rows"]}
    assert rows["numbers_match"] == 4 and rows["dates_times_match"] == 1 and rows["same_case_only"] == 1
    assert rows["format"] == 0 and "model" not in rows
    assert m["check_failures"]["rows"][0]["check"] == "numbers_match"   # most frequent first
    assert m["check_failures"]["attempts"] == 7
    # Times: 20, 60, 120, 40 seconds.
    assert m["time_to_draft"] == {"average": 60.0, "fastest": 20.0, "slowest": 120.0, "reports": 4}
    # Edits: 4 reports reached the analyst (not the error one); RPT-0001 and RPT-0005 were edited.
    assert m["edits"]["edit_rate"] == {"count": 2, "of": 4, "rate": 0.5}
    assert m["edits"]["by_section"] == [("transaction_timeline", 2), ("case_summary", 1)]
    # Decisions.
    assert m["decisions"] == {"approved": 1, "rejected": 1, "waiting": 2, "total": 4}


def test_empty_database_shows_no_data_yet(tmp_path):
    db = tmp_path / "empty.db"
    conn = get_connection(db)
    create_tables(conn)
    conn.close()
    m = calculate_metrics(db)
    for key in ["first_time_failure", "tries", "check_failures", "time_to_draft", "edits", "decisions"]:
        assert m[key] == NO_DATA, key
    assert m["reports_checked"] == 0


def test_metrics_page_only_for_compliance_head_and_admin(web_db, tmp_path):  # noqa: F811
    client = client_for(web_db, tmp_path)
    assert "/login" in client.get("/metrics").headers["Location"]          # not logged in
    login(client)
    assert client.get("/metrics").status_code == 403                         # analyst
    client.get("/logout")
    for user, password in [("compliance1", "demo-compliance-1"), ("admin1", "demo-admin-1")]:
        login(client, user, password)
        page = client.get("/metrics")
        assert page.status_code == 200
        assert "no data yet" in page.get_data(as_text=True)                  # empty so far
        client.get("/logout")


def test_metrics_page_shows_numbers_with_explanations(web_db, tmp_path):  # noqa: F811
    add_rows(web_db)
    client = client_for(web_db, tmp_path)
    login(client, "compliance1", "demo-compliance-1")
    page = client.get("/metrics").get_data(as_text=True)
    assert "50%" in page and "(2 of 4)" in page                               # first-time failure
    assert "1.75" in page                                                     # average tries
    assert "Share of reports whose first draft failed" in page                # plain-words line
    assert "numbers_match" in page
