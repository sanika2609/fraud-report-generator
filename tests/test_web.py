"""
test_web.py - tests for the Flask web app (app/web.py) using Flask's test client
and FAKE models only (no real API calls).

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import copy
import sqlite3

import pytest

from db_setup import get_connection
from fake_model import build_correct_report, make_fake_model, make_sequence_model
from load_dummy_data import load_all_cases
from loop import tamper_one_number
from web import create_app


# ---------- setup ----------

@pytest.fixture
def web_db(tmp_path):
    """A fresh database for every test, so tests cannot affect each other."""
    path = tmp_path / "web.db"
    conn = get_connection(path)
    load_all_cases(conn)
    conn.close()
    return path


def always_wrong_model(case):
    """A fake model that always returns a report with one wrong total (never fixed)."""
    wrong, _note = tamper_one_number(build_correct_report(case))
    return make_sequence_model([wrong])


def client_for(web_db, tmp_path, model_factory=make_fake_model, csrf=False):
    app = create_app(db_path=web_db, runs_dir=tmp_path / "runs", model_factory=model_factory, testing=True)
    app.config["CSRF_ENABLED"] = csrf
    return app.test_client()


def login(client, username="analyst1", password="demo-analyst-1"):
    return client.post("/login", data={"username": username, "password": password})


def query(web_db, sql, params=()):
    conn = sqlite3.connect(web_db)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(sql, params)]
    conn.close()
    return rows


def generate(client, alert_id="A-1001"):
    response = client.post(f"/alerts/{alert_id}/generate")
    assert response.status_code == 302
    return response.headers["Location"].rsplit("/", 1)[-1]  # the new report ID


# ---------- login ----------

def test_not_logged_in_is_redirected_to_login(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    for path in ["/", "/review/RPT-0001"]:
        response = client.get(path)
        assert response.status_code == 302
        assert "/login" in response.headers["Location"]
    assert client.post("/alerts/A-1001/generate").status_code == 302  # actions too


def test_login_wrong_and_right_password_are_audited(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    assert login(client, password="wrong").status_code == 401
    assert login(client).status_code == 302
    actions = [r["action"] for r in query(web_db, "SELECT action FROM audit_log ORDER BY audit_id")]
    assert actions == ["login_failed", "login"]


def test_passwords_are_stored_hashed(web_db):
    for row in query(web_db, "SELECT password_hash FROM users"):
        assert not row["password_hash"].startswith("demo-")


# ---------- generate ----------

def test_generate_creates_report_and_loop_runs(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    report = query(web_db, "SELECT * FROM reports WHERE report_id = ?", (report_id,))[0]
    assert report["alert_id"] == "A-1001" and report["status"] == "draft"
    assert len(query(web_db, "SELECT * FROM loop_runs WHERE report_id = ?", (report_id,))) == 1
    assert query(web_db, "SELECT * FROM audit_log WHERE action = 'generate_report'")[0]["target"] == report_id

    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "DRAFT - NOT APPROVED" in page
    assert 'data-id="TXN-0105"' in page        # statements show clickable source IDs


def test_only_analyst_can_generate(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client, "compliance1", "demo-compliance-1")
    assert client.post("/alerts/A-1001/generate").status_code == 403


# ---------- review screen ----------

def test_needs_manual_attention_report_shows_failed_checks(web_db, tmp_path):
    client = client_for(web_db, tmp_path, model_factory=always_wrong_model)
    login(client)
    report_id = generate(client)
    assert query(web_db, "SELECT status FROM reports WHERE report_id = ?", (report_id,))[0]["status"] \
        == "needs_manual_attention"
    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "NEEDS MANUAL ATTENTION" in page
    assert "Total wrong" in page and "numbers_match" in page


def test_review_shows_only_its_own_alert(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    page = client.get(f"/review/{generate(client, 'A-1008')}").get_data(as_text=True)
    assert "Rohan Mehra" in page
    for other in ["Rohan Mehta", "TXN-0305", "LOG-0302", "999900314520", "A-1003"]:
        assert other not in page, other


# ---------- edit (Loop B) ----------

def test_edit_creates_feedback_with_before_and_after(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    new_text = "The alert ID is A-1001. [A-1001]\nAnalyst note: customer reported the phone stolen. [LOG-0107]"
    response = client.post(f"/review/{report_id}/edit", data={
        "section_id": "case_summary", "new_text": new_text, "category": "missing_detail",
        "reason": "Added the customer's report"})
    assert response.status_code == 302

    feedback = query(web_db, "SELECT * FROM analyst_feedback WHERE report_id = ?", (report_id,))
    assert len(feedback) == 1
    f = feedback[0]
    assert f["section"] == "case_summary" and f["category"] == "missing_detail"
    assert "The alert covers 4 flagged transactions." in f["original_text"]   # text before
    assert f["edited_text"] == new_text                                       # text after
    assert f["analyst_name"] == "analyst1" and f["reason"] == "Added the customer's report" and f["created_at"]

    report = query(web_db, "SELECT * FROM reports WHERE report_id = ?", (report_id,))[0]
    assert report["version"] == 2 and report["status"] == "in_review"
    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "not re-checked by the tally checks" in page
    assert "Re-run checks on my edits" in page
    assert query(web_db, "SELECT * FROM audit_log WHERE action = 'edit_section'")


def test_edit_without_reason_or_category_is_refused(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    for data in [{"section_id": "case_summary", "new_text": "x", "category": "wording", "reason": ""},
                 {"section_id": "case_summary", "new_text": "x", "category": "", "reason": "why"}]:
        client.post(f"/review/{report_id}/edit", data=data)
    assert query(web_db, "SELECT * FROM analyst_feedback") == []


def test_recheck_finds_a_wrong_figure_in_an_edit(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/edit", data={
        "section_id": "case_summary", "category": "wrong_figure", "reason": "test",
        "new_text": "Total flagged debits: 52,000.00 INR. [TXN-0105]\nAlso see TXN-0305."})
    client.post(f"/review/{report_id}/recheck")
    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "Figure 52,000.00 does not match" in page
    assert "TXN-0305 belongs to another case" in page


# ---------- reject ----------

def test_reject_without_reason_is_refused(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/reject", data={"category": "wording", "reason": "  "})
    assert query(web_db, "SELECT status FROM reports WHERE report_id = ?", (report_id,))[0]["status"] == "draft"
    assert query(web_db, "SELECT * FROM analyst_feedback") == []

    client.post(f"/review/{report_id}/reject", data={"category": "wrong_figure", "reason": "Totals look off"})
    assert query(web_db, "SELECT status FROM reports WHERE report_id = ?", (report_id,))[0]["status"] == "rejected"
    f = query(web_db, "SELECT * FROM analyst_feedback")[0]
    assert f["section"] == "whole_report" and f["reason"] == "Totals look off"
    assert query(web_db, "SELECT * FROM audit_log WHERE action = 'reject_report'")


# ---------- approve and file ----------

def test_approve_sets_approved_and_writes_audit(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/approve", data={
        "risk_rating": "high", "final_action": "Restrict or freeze the account, pending review"})
    report = query(web_db, "SELECT * FROM reports WHERE report_id = ?", (report_id,))[0]
    assert report["status"] == "approved"
    assert report["approved_by"] == "analyst1" and report["approved_at"]
    assert report["final_risk_rating"] == "high"
    audit = query(web_db, "SELECT * FROM audit_log WHERE action = 'approve_report'")
    assert audit[0]["username"] == "analyst1" and audit[0]["target"] == report_id
    assert "DRAFT - NOT APPROVED" not in client.get(f"/review/{report_id}").get_data(as_text=True)


def test_approve_needs_analyst_decisions(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/approve", data={"risk_rating": "", "final_action": ""})
    assert query(web_db, "SELECT status FROM reports")[0]["status"] == "draft"


def test_failed_report_needs_manual_tick_to_approve(web_db, tmp_path):
    client = client_for(web_db, tmp_path, model_factory=always_wrong_model)
    login(client)
    report_id = generate(client)
    decision = {"risk_rating": "medium", "final_action": "Continue monitoring the account"}
    client.post(f"/review/{report_id}/approve", data=decision)
    assert query(web_db, "SELECT status FROM reports")[0]["status"] == "needs_manual_attention"
    client.post(f"/review/{report_id}/approve", data={**decision, "manual_ack": "yes"})
    assert query(web_db, "SELECT status FROM reports")[0]["status"] == "approved"


def test_non_analyst_cannot_approve(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.get("/logout")
    for user, password in [("compliance1", "demo-compliance-1"), ("admin1", "demo-admin-1")]:
        login(client, user, password)
        assert client.get(f"/review/{report_id}").status_code == 200   # can view
        response = client.post(f"/review/{report_id}/approve", data={
            "risk_rating": "low", "final_action": "Continue monitoring the account"})
        assert response.status_code == 403                               # cannot approve
        client.get("/logout")
    assert query(web_db, "SELECT status FROM reports")[0]["status"] == "draft"


def test_file_only_after_approval(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/file")
    assert query(web_db, "SELECT status FROM reports")[0]["status"] == "draft"
    client.post(f"/review/{report_id}/approve", data={
        "risk_rating": "low", "final_action": "Continue monitoring the account"})
    client.post(f"/review/{report_id}/file")
    assert query(web_db, "SELECT status, filed_at FROM reports")[0]["status"] == "filed"
    # A filed report can no longer be edited.
    response = client.post(f"/review/{report_id}/edit", data={
        "section_id": "case_summary", "new_text": "x", "category": "wording", "reason": "r"})
    assert response.status_code == 409


# ---------- form token ----------

def test_post_without_form_token_is_refused(web_db, tmp_path):
    client = client_for(web_db, tmp_path, csrf=True)
    with client.session_transaction() as s:
        s["user"] = {"user_id": 1, "username": "analyst1", "full_name": "Demo Analyst One", "role": "analyst"}
    assert client.post("/alerts/A-1001/generate").status_code == 400
    assert query(web_db, "SELECT * FROM reports") == []


# ---------- Phase 4 compliance walk-through fixes (F-13, F-14, F-15) ----------

def test_F13_alert_list_shows_every_report_not_only_the_newest(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    good = generate(client)                                   # a passing draft ...
    conn = get_connection(web_db)                             # ... then a later failed try
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at)"
                 " VALUES ('RPT-0099', 'A-1001', 1, 'full', 'error', '2026-12-03T10:00:00', '2026-12-03T10:00:00')")
    conn.commit()
    conn.close()
    login(client, "compliance1", "demo-compliance-1")
    page = client.get("/").get_data(as_text=True)
    assert f'/review/{good}"' in page and '/review/RPT-0099"' in page   # both reachable
    # F-19 changed the order on purpose: the working draft is shown first, the failed try is folded below it.
    assert page.index(good) < page.index("1 failed try") < page.index("RPT-0099")


def test_F19_failed_tries_are_folded_and_working_reports_stay_newest_first(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    first, second = generate(client), generate(client)
    conn = get_connection(web_db)
    for rid in ("RPT-0097", "RPT-0098"):
        conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at)"
                     f" VALUES ('{rid}', 'A-1001', 1, 'full', 'error', '2026-12-03T10:00:00', '2026-12-03T10:00:00')")
    conn.commit()
    conn.close()
    page = client.get("/").get_data(as_text=True)
    assert page.index(second) < page.index(first)                       # working reports: newest first
    fold = page.index('<details class="failed-tries">')
    assert "2 failed" in page and fold < page.index("RPT-0098") and fold < page.index("RPT-0097")
    assert page.index(first) < fold                                     # failed tries come after the drafts


def test_F19_error_report_page_names_the_model_problem(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    conn = get_connection(web_db)
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at)"
                 " VALUES ('RPT-0096', 'A-1001', 1, 'full', 'error', '2026-12-03T10:00:00', '2026-12-03T10:00:00')")
    conn.execute("INSERT INTO loop_runs (report_id, alert_id, attempt_no, checks_passed, checks_failed, errors_json,"
                 " model_name, prompt_version, result, started_at, finished_at, duration_seconds) VALUES"
                 " ('RPT-0096', 'A-1001', 1, 0, 0, ?, 'test-model', 'v3', 'model_error', '2026-12-03T10:00:00',"
                 " '2026-12-03T10:00:05', 5)",
                 ('[{"check": "model", "claim_id": null, "message": "The free DAILY quota is used up."}]',))
    conn.commit()
    conn.close()
    page = client.get("/review/RPT-0096").get_data(as_text=True)
    assert "Problem reaching the AI model:" in page and "The free DAILY quota is used up." in page
    assert "Nothing was invented" in page


def test_F14_reports_left_generating_are_marked_interrupted(web_db, tmp_path):
    from web import mark_interrupted_reports
    conn = get_connection(web_db)
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at)"
                 " VALUES ('RPT-0098', 'A-1002', 1, 'full', 'generating', '2026-12-02T10:00:00', '2026-12-02T10:00:00')")
    conn.commit()
    conn.close()
    assert mark_interrupted_reports(web_db) == ["RPT-0098"]
    assert mark_interrupted_reports(web_db) == []                       # running it again changes nothing
    report = query(web_db, "SELECT status, decision_reason FROM reports WHERE report_id = 'RPT-0098'")[0]
    assert report["status"] == "error" and "interrupted" in report["decision_reason"]
    assert query(web_db, "SELECT target FROM audit_log WHERE action = 'mark_interrupted'")[0]["target"] == "RPT-0098"
    client = client_for(web_db, tmp_path)
    login(client, "compliance1", "demo-compliance-1")
    page = client.get("/review/RPT-0098").get_data(as_text=True)
    assert "could not be generated" in page and "interrupted" in page


def test_F15_read_only_notice_for_compliance_and_admin_not_for_analyst(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    assert "read-only" not in client.get(f"/review/{report_id}").get_data(as_text=True)
    for username, password in [("compliance1", "demo-compliance-1"), ("admin1", "demo-admin-1")]:
        login(client, username, password)
        page = client.get(f"/review/{report_id}").get_data(as_text=True)
        assert "read-only" in page and "Edit a section" not in page
