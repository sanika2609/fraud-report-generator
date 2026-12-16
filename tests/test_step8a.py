"""
test_step8a.py - Step 8A: case page, generate guard, "draft exists" question, search and filters,
role-based pages and links, and the "filed only after approval" rule.

Fake models only (no real API calls). Every test gets its own fresh database.
Run:  .\\.venv\\Scripts\\python -m pytest -v tests/test_step8a.py
"""

import re
import sqlite3
import threading
import time

import pytest

from db_setup import get_connection
from fake_model import make_fake_model
from load_dummy_data import load_all_cases
from model_client import ModelError
from web import create_app

DRAFT_QUESTION = "A draft already exists for this alert. Generate a new one?"


@pytest.fixture
def web_db(tmp_path):
    path = tmp_path / "web.db"
    conn = get_connection(path)
    load_all_cases(conn)
    conn.close()
    return path


def make_client(web_db, tmp_path, model_factory=make_fake_model):
    app = create_app(db_path=web_db, runs_dir=tmp_path / "runs", model_factory=model_factory, testing=True)
    return app, app.test_client()


def login(client, username="analyst1", password="demo-analyst-1"):
    return client.post("/login", data={"username": username, "password": password})


def query(web_db, sql, params=()):
    conn = sqlite3.connect(web_db)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return rows


def ids_of(web_db, alert_id):
    """Every source ID and the account number that belong to one alert."""
    ids = set()
    for table, column in [("transactions", "txn_id"), ("devices_logs", "log_id"), ("kyc_aml", "kyc_id")]:
        ids |= {r[0] for r in query(web_db, f"SELECT {column} FROM {table} WHERE alert_id = ?", (alert_id,))}
    ids.add(query(web_db, "SELECT c.account_number FROM alerts a JOIN customers c ON c.customer_id = a.customer_id "
                          "WHERE a.alert_id = ?", (alert_id,))[0][0])
    return ids


def listed_alerts(page):
    return set(re.findall(r'href="/alerts/(A-\d+)"', page))


# ---------- 1. case page ----------

def test_case_page_shows_this_alert_and_nothing_from_the_look_alike(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    for alert_id, other_id, own_name, other_name in [("A-1008", "A-1003", "Rohan Mehra", "Rohan Mehta"),
                                                     ("A-1003", "A-1008", "Rohan Mehta", "Rohan Mehra")]:
        response = client.get(f"/alerts/{alert_id}")
        assert response.status_code == 200
        page = response.get_data(as_text=True)
        assert own_name in page and other_name not in page
        flagged = {r[0] for r in query(web_db, "SELECT txn_id FROM transactions WHERE alert_id = ? "
                                               "AND flagged_by_alert = 1", (alert_id,))}
        assert all(t in page for t in flagged)                               # its flagged transactions
        assert not [i for i in ids_of(web_db, other_id) if i in page]        # nothing of the other case
        assert "Back to Alerts" in page and "Timeline" in page and "KYC / AML" in page
    assert query(web_db, "SELECT COUNT(*) FROM reports")[0][0] == 0           # viewing generates nothing


def test_case_page_has_generate_for_analyst_only_and_404_for_unknown(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    assert 'action="/alerts/A-1001/generate"' in client.get("/alerts/A-1001").get_data(as_text=True)
    assert client.get("/alerts/A-9999").status_code == 404
    login(client, "compliance1", "demo-compliance-1")
    page = client.get("/alerts/A-1001").get_data(as_text=True)
    assert 'action="/alerts/A-1001/generate"' not in page and "Back to Alerts" in page


def test_alert_id_on_the_list_links_to_the_case_page(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    assert listed_alerts(client.get("/").get_data(as_text=True)) == {r[0] for r in query(web_db, "SELECT alert_id FROM alerts")}


# ---------- 2. generate: one run per alert, failures keep no report ----------

def test_second_generate_while_one_is_running_is_refused(web_db, tmp_path):
    release = threading.Event()

    def slow_factory(case):
        fake = make_fake_model(case)
        def model(prompt):
            release.wait(10)          # hold the first run until the second request has been tried
            return fake(prompt)
        return model

    app, first = make_client(web_db, tmp_path, slow_factory)
    second = app.test_client()
    login(first)
    login(second)
    responses = {}
    worker = threading.Thread(target=lambda: responses.setdefault("first", first.post("/alerts/A-1001/generate")))
    worker.start()
    for _ in range(100):              # wait until the first run has really started
        if "A-1001" in app.config["GENERATING"]:
            break
        time.sleep(0.05)
    assert "A-1001" in app.config["GENERATING"]
    refused = second.post("/alerts/A-1001/generate")
    release.set()
    worker.join(10)
    assert refused.status_code == 409 and "already being generated" in refused.get_data(as_text=True)
    assert responses["first"].status_code == 302
    assert query(web_db, "SELECT COUNT(*) FROM reports WHERE alert_id = 'A-1001'")[0][0] == 1   # only one report
    assert app.config["GENERATING"] == set()                                                    # lock released
    assert query(web_db, "SELECT COUNT(*) FROM audit_log WHERE action = 'generate_refused'")[0][0] == 1


def test_a_report_still_marked_generating_also_blocks_a_new_run(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    conn = sqlite3.connect(web_db)
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at) "
                 "VALUES ('RPT-0050', 'A-1002', 1, 'full', 'generating', '2026-12-08T10:00:00', '2026-12-08T10:00:00')")
    conn.commit()
    conn.close()
    assert client.post("/alerts/A-1002/generate").status_code == 409
    assert query(web_db, "SELECT COUNT(*) FROM reports")[0][0] == 1


def test_failed_run_shows_message_and_keeps_no_empty_report(web_db, tmp_path):
    def broken_factory(case):
        def model(prompt):
            raise ModelError("Could not reach Gemini. Check your internet connection.")
        return model

    app, client = make_client(web_db, tmp_path, broken_factory)
    login(client)
    response = client.post("/alerts/A-1001/generate", data={"back": "case"}, follow_redirects=True)
    page = response.get_data(as_text=True)
    assert "could not be generated, and no report was saved" in page and "internet connection" in page
    assert "Case A-1001" in page                                     # back on the case page, button usable
    assert query(web_db, "SELECT COUNT(*) FROM reports")[0][0] == 0  # no empty report
    assert query(web_db, "SELECT report_id, result FROM loop_runs") == [(None, "model_error")]
    assert app.config["GENERATING"] == set()
    assert client.post("/alerts/A-1001/generate").status_code == 302  # a new try is allowed straight away


# ---------- 3. "a draft already exists" question ----------

def test_draft_question_appears_only_when_a_draft_exists(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    assert DRAFT_QUESTION not in client.get("/alerts/A-1001").get_data(as_text=True)
    assert DRAFT_QUESTION not in client.get("/").get_data(as_text=True)
    client.post("/alerts/A-1001/generate")                            # now A-1001 has a draft
    case_page = client.get("/alerts/A-1001").get_data(as_text=True)
    assert DRAFT_QUESTION in case_page and 'data-confirm="yes"' in case_page
    assert DRAFT_QUESTION not in client.get("/alerts/A-1002").get_data(as_text=True)
    alerts_page = client.get("/").get_data(as_text=True)
    form = re.search(r'<form[^>]*action="/alerts/A-1001/generate"[^>]*>', alerts_page).group(0)
    assert "data-confirm" in form
    other = re.search(r'<form[^>]*action="/alerts/A-1002/generate"[^>]*>', alerts_page).group(0)
    assert "data-confirm" not in other
    client.post("/alerts/A-1001/generate")                            # old draft kept, newest first
    reports = [r[0] for r in query(web_db, "SELECT report_id FROM reports WHERE alert_id = 'A-1001' ORDER BY report_id")]
    page = client.get("/").get_data(as_text=True)
    assert len(reports) == 2 and page.index(reports[1]) < page.index(reports[0])


# ---------- 4. search and filters ----------

@pytest.mark.parametrize("address, expected", [
    ("/?q=rohan", {"A-0901", "A-1003", "A-1008"}),            # Rohan Mehta (2 alerts) and Rohan Mehra
    ("/?q=a-1004", {"A-1004"}),                                # alert ID, any case
    ("/?q=MEHRA", {"A-1008"}),
    ("/?status=closed", {"A-0901", "A-0902"}),
    ("/?type=account_takeover", {"A-1003", "A-1008"}),
    ("/?q=rohan&type=account_takeover", {"A-1003", "A-1008"}),
    ("/?q=rohan&status=open", {"A-1003", "A-1008"}),
    ("/?q=nobody-has-this-name", set()),
])
def test_search_and_filters_return_the_right_alerts(web_db, tmp_path, address, expected):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    page = client.get(address).get_data(as_text=True)
    assert listed_alerts(page) == expected
    if not expected:
        assert "No alerts match" in page


# ---------- 5. pages and links by role ----------

@pytest.mark.parametrize("user, password, metrics, audit_log", [
    ("analyst1", "demo-analyst-1", 403, 403),
    ("compliance1", "demo-compliance-1", 200, 403),
    ("admin1", "demo-admin-1", 200, 200),
])
def test_metrics_and_audit_log_by_role(web_db, tmp_path, user, password, metrics, audit_log):
    _app, client = make_client(web_db, tmp_path)
    login(client, user, password)
    home = client.get("/").get_data(as_text=True)
    assert ('href="/metrics"' in home) == (metrics == 200)            # link shown only to allowed roles
    assert ('href="/audit"' in home) == (audit_log == 200)
    assert client.get("/metrics").status_code == metrics               # and the server refuses the rest
    assert client.get("/audit").status_code == audit_log
    if audit_log == 200:
        assert "Audit log" in client.get("/audit").get_data(as_text=True)


# ---------- 6. filed only after approval ----------

def test_earlier_alerts_are_closed_not_filed(web_db):
    assert query(web_db, "SELECT alert_id, status FROM alerts WHERE alert_id IN ('A-0901', 'A-0902') "
                         "ORDER BY alert_id") == [("A-0901", "closed"), ("A-0902", "closed")]
    assert query(web_db, "SELECT COUNT(*) FROM alerts WHERE status = 'filed'")[0][0] == 0


def test_alert_cannot_be_filed_without_an_approved_report(web_db, tmp_path):
    conn = get_connection(web_db)
    with pytest.raises(sqlite3.IntegrityError, match="only when it has an approved report"):
        conn.execute("UPDATE alerts SET status = 'filed' WHERE alert_id = 'A-1001'")   # no report at all
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO alerts (alert_id, customer_id, alert_type, raised_at, status) "
                     "VALUES ('A-7777', 'CUS-0001', 'test', '2026-12-08T10:00:00', 'filed')")
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, created_at, updated_at) "
                 "VALUES ('RPT-0060', 'A-1001', 1, 'full', 'draft', '2026-12-08T10:00:00', '2026-12-08T10:00:00')")
    with pytest.raises(sqlite3.IntegrityError):                                         # a draft is not enough
        conn.execute("UPDATE alerts SET status = 'filed' WHERE alert_id = 'A-1001'")
    conn.execute("UPDATE reports SET status = 'approved', approved_by = 'analyst1', approved_at = '2026-12-08T11:00:00' "
                 "WHERE report_id = 'RPT-0060'")
    conn.execute("UPDATE alerts SET status = 'filed' WHERE alert_id = 'A-1001'")       # now it is allowed
    conn.commit()
    conn.close()
    assert query(web_db, "SELECT status FROM alerts WHERE alert_id = 'A-1001'") == [("filed",)]


def test_filing_through_the_app_files_report_and_alert_together(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    report_id = client.post("/alerts/A-1002/generate").headers["Location"].rsplit("/", 1)[-1]
    client.post(f"/review/{report_id}/approve", data={
        "risk_rating": "high", "final_action": "Restrict or freeze the account, pending review"})
    assert query(web_db, "SELECT status FROM reports WHERE report_id = ?", (report_id,)) == [("approved",)]
    client.post(f"/review/{report_id}/file")
    assert query(web_db, "SELECT status FROM reports WHERE report_id = ?", (report_id,)) == [("filed",)]
    assert query(web_db, "SELECT status FROM alerts WHERE alert_id = 'A-1002'") == [("filed",)]


# ---------- Step 8B (O-12): reports only for open alerts ----------

@pytest.mark.parametrize("alert_id, status", [("A-0901", "closed"), ("A-0902", "closed")])
def test_closed_alert_has_no_generate_button_and_server_refuses(web_db, tmp_path, alert_id, status):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    message = f"This alert is {status}. Reports are made only for open alerts."
    case_page = client.get(f"/alerts/{alert_id}").get_data(as_text=True)
    assert message in case_page and f'action="/alerts/{alert_id}/generate"' not in case_page
    alerts_page = client.get("/").get_data(as_text=True)
    assert f'action="/alerts/{alert_id}/generate"' not in alerts_page
    assert 'action="/alerts/A-1001/generate"' in alerts_page            # open alerts keep the button
    response = client.post(f"/alerts/{alert_id}/generate")              # a hand-made request is refused
    assert response.status_code == 409 and message in response.get_data(as_text=True)
    assert query(web_db, "SELECT COUNT(*) FROM reports WHERE alert_id = ?", (alert_id,))[0][0] == 0
    assert query(web_db, "SELECT COUNT(*) FROM loop_runs WHERE alert_id = ?", (alert_id,))[0][0] == 0
    assert query(web_db, "SELECT details FROM audit_log WHERE action = 'generate_refused' AND target = ?",
                 (alert_id,)) == [(f"alert status is '{status}'",)]


def test_filed_alert_cannot_get_a_new_report(web_db, tmp_path):
    _app, client = make_client(web_db, tmp_path)
    login(client)
    report_id = client.post("/alerts/A-1002/generate").headers["Location"].rsplit("/", 1)[-1]
    client.post(f"/review/{report_id}/approve", data={
        "risk_rating": "high", "final_action": "Restrict or freeze the account, pending review"})
    client.post(f"/review/{report_id}/file")
    assert query(web_db, "SELECT status FROM alerts WHERE alert_id = 'A-1002'") == [("filed",)]
    assert 'action="/alerts/A-1002/generate"' not in client.get("/alerts/A-1002").get_data(as_text=True)
    assert client.post("/alerts/A-1002/generate").status_code == 409
    assert query(web_db, "SELECT COUNT(*) FROM reports WHERE alert_id = 'A-1002'")[0][0] == 1   # only the filed one
