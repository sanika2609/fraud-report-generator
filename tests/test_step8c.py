"""
test_step8c.py - Step 8C: the analyst is told WHY a report was rejected, needs manual attention,
or could not be generated - on the review page and in one line on the alert list.

Fake models only (no real API calls). Every test gets its own fresh database.
Run:  .\\.venv\\Scripts\\python -m pytest -v tests/test_step8c.py
"""

import pytest

from check_explanations import CHECK_EXPLANATIONS, explain, short_label
from db_setup import get_connection
from fake_model import build_correct_report, make_fake_model, make_sequence_model
from load_dummy_data import load_all_cases
from loop import tamper_one_number
from report_checks import CHECK_NAMES
from web import create_app


@pytest.fixture
def web_db(tmp_path):
    path = tmp_path / "web.db"
    conn = get_connection(path)
    load_all_cases(conn)
    conn.close()
    return path


def always_wrong_model(case):
    """A fake model that always returns one wrong total (never fixed) -> needs manual attention."""
    wrong, _note = tamper_one_number(build_correct_report(case))
    return make_sequence_model([wrong])


def client_for(web_db, tmp_path, model_factory=make_fake_model):
    app = create_app(db_path=web_db, runs_dir=tmp_path / "runs", model_factory=model_factory, testing=True)
    app.config["CSRF_ENABLED"] = False
    return app.test_client()


def login(client, username="analyst1", password="demo-analyst-1"):
    return client.post("/login", data={"username": username, "password": password})


def generate(client, alert_id="A-1001"):
    response = client.post(f"/alerts/{alert_id}/generate")
    assert response.status_code == 302
    return response.headers["Location"].rsplit("/", 1)[-1]


def add_error_report(web_db, report_id, errors_json=None, decision_reason=None):
    """Put a failed ('error') report in the database, with or without the errors of its last try."""
    conn = get_connection(web_db)
    conn.execute("INSERT INTO reports (report_id, alert_id, version, report_type, status, decision_reason, "
                 "created_at, updated_at) VALUES (?, 'A-1001', 1, 'full', 'error', ?, '2026-12-03T10:00:00', "
                 "'2026-12-03T10:00:00')", (report_id, decision_reason))
    if errors_json:
        conn.execute("INSERT INTO loop_runs (report_id, alert_id, attempt_no, checks_passed, checks_failed, "
                     "errors_json, model_name, prompt_version, result, started_at, finished_at, duration_seconds)"
                     " VALUES (?, 'A-1001', 1, 0, 0, ?, 'test-model', 'v3', 'model_error', '2026-12-03T10:00:00',"
                     " '2026-12-03T10:00:05', 5)", (report_id, errors_json))
    conn.commit()
    conn.close()


# ---------- the plain words ----------

def test_every_check_has_plain_words():
    for name in CHECK_NAMES + ["model"]:
        label, sentence = CHECK_EXPLANATIONS[name]
        assert label and sentence.endswith(".")
        assert short_label(name) == label and explain(name) == sentence
    assert short_label("some_new_check") == "some_new_check" and explain("some_new_check") == ""


# ---------- rejected ----------

def test_rejected_report_shows_who_when_category_and_reason(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/reject", data={"category": "wrong_figure", "reason": "Totals look off"})

    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "REJECTED by analyst1 on" in page
    assert "Category: Wrong figure" in page and "Reason: Totals look off" in page
    assert "will never be filed" in page

    alerts = client.get("/").get_data(as_text=True)
    assert 'class="report-reason">Reason: Totals look off<' in alerts

    login(client, "compliance1", "demo-compliance-1")              # other roles see the reason too
    assert "Reason: Totals look off" in client.get(f"/review/{report_id}").get_data(as_text=True)


def test_long_reason_is_shortened_on_the_list_but_full_on_the_review_page(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    reason = "The total of the flagged debits does not match the statement " * 3 + "END"
    client.post(f"/review/{report_id}/reject", data={"category": "other", "reason": reason})
    alerts = client.get("/").get_data(as_text=True)
    assert "END" not in alerts and "…" in alerts
    assert reason.strip() in client.get(f"/review/{report_id}").get_data(as_text=True)


def test_reason_text_is_escaped_not_run(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    report_id = generate(client)
    client.post(f"/review/{report_id}/reject", data={"category": "other", "reason": "<script>alert(1)</script>"})
    for page in (client.get("/").get_data(as_text=True), client.get(f"/review/{report_id}").get_data(as_text=True)):
        assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


# ---------- needs manual attention ----------

def test_needs_manual_attention_shows_plain_words(web_db, tmp_path):
    client = client_for(web_db, tmp_path, model_factory=always_wrong_model)
    login(client)
    report_id = generate(client)
    page = client.get(f"/review/{report_id}").get_data(as_text=True)
    assert "NEEDS MANUAL ATTENTION" in page
    assert explain("numbers_match") in page and "numbers_match" in page and "Total wrong" in page

    alerts = client.get("/").get_data(as_text=True)
    assert "1 check failed: numbers don&#39;t match" in alerts


# ---------- not generated (error) ----------

def test_error_report_shows_its_cause_on_the_list(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    add_error_report(web_db, "RPT-0096",
                     errors_json='[{"check": "model", "claim_id": null, "message": "The free DAILY quota is used up."}]')
    add_error_report(web_db, "RPT-0097", decision_reason="interrupted: the app was stopped while generating")
    alerts = client.get("/").get_data(as_text=True)
    assert "Not generated: The free DAILY quota is used up." in alerts
    assert "Not generated: interrupted: the app was stopped while generating" in alerts


def test_draft_report_has_no_reason_line(web_db, tmp_path):
    client = client_for(web_db, tmp_path)
    login(client)
    generate(client)
    assert 'class="report-reason"' not in client.get("/").get_data(as_text=True)
