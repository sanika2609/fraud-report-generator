"""
web.py - the Flask web app for analysts.

Start it from the project folder:
    .\\.venv\\Scripts\\python app/web.py
then open http://127.0.0.1:5000 in a browser.

Pages:
    /login                      log in (demo users: see docs/03-development.md)
    /                           alert intake: list of alerts, search + filters, "Generate report"
    /alerts/<alert_id>          case page (read-only): alert, customer, KYC/AML, flagged transactions, timeline
    /review/<report_id>         review screen: draft on the left, evidence on the right
    /metrics                    compliance head and admin only
    /audit                      audit log, admin only
Actions (POST, analyst only):  generate, edit a section, re-run checks on edits,
                                reject (reason required), approve, file.

Rules built in:
  * Every page needs a login. Only the "analyst" role can change reports.
  * The AI never approves. Only an analyst clicking Approve sets "approved".
  * Every login, generation, edit, re-check, approval, rejection and filing is audit-logged.
  * The review screen shows data of its own alert only (collect_case for that alert).
"""

import json
import os
import secrets
import sqlite3
import sys
import threading
from datetime import datetime
from functools import wraps
from pathlib import Path

from dotenv import load_dotenv
import io

from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "checks"))  # the checks live in checks/, apart from the app

from audit import write_audit  # noqa: E402
from check_explanations import explain, short_label  # noqa: E402  (Step 8C: plain words for check names)
from collector import collect_case  # noqa: E402
from db_setup import create_tables, get_connection  # noqa: E402
from edit_checks import check_edited_text  # noqa: E402
from exporter import ExportError, export_report  # noqa: E402
from metrics import NO_DATA, calculate_metrics  # noqa: E402
from fake_model import make_fake_model  # noqa: E402
from loop import run_report_loop  # noqa: E402
from prompt_builder import load_template  # noqa: E402
from renderer import build_sections, case_records, render_report_html  # noqa: E402
from timeline import build_timeline  # noqa: E402
from users import ROLES, check_login  # noqa: E402

FEEDBACK_CATEGORIES = {
    "wrong_figure": "Wrong figure",
    "missing_detail": "Missing detail",
    "wording": "Wording",
    "format": "Format",
    "other": "Other",
}
EDITABLE_STATUSES = ("draft", "in_review", "needs_manual_attention")
DRAFT_STATUSES = ("draft", "in_review")   # Step 8A: "a draft already exists" means one of these
# Step 8B (O-12): reports are made only for OPEN alerts. A closed or filed alert is finished; an earlier
# alert (e.g. A-0901) has no evidence of its own, so a report for it could only be empty or invented.
GENERATE_ALERT_STATUSES = ("open",)
CLOSED_ALERT_MESSAGE = "This alert is {status}. Reports are made only for open alerts."


def default_model_factory(case_data):
    """Which model "Generate report" uses: the real one, or the fake one if MODEL_PROVIDER=offline."""
    if os.getenv("MODEL_PROVIDER", "gemini").strip().lower() == "offline":
        return make_fake_model(case_data)
    return None  # None = the real model in model_client.py


def create_app(db_path=None, runs_dir=None, model_factory=None, testing=False):
    """Build the Flask app. Tests pass a temporary database and a fake model factory."""
    load_dotenv(PROJECT_ROOT / ".env")
    app = Flask(__name__, template_folder="templates", static_folder="static")
    # The secret key signs the login cookie. A missing or placeholder key gets a random one instead
    # (safe, but everyone is logged out when the app restarts).
    secret = os.getenv("FLASK_SECRET_KEY", "")
    app.secret_key = secret if secret and not secret.startswith("paste-") else secrets.token_hex(32)
    app.config.update(DB_PATH=db_path, RUNS_DIR=runs_dir, TESTING=testing,
                      MODEL_FACTORY=model_factory or default_model_factory, CSRF_ENABLED=not testing)
    # Step 8A: make sure the database rules (e.g. "filed only after approval") exist. Keeps all data.
    conn = get_connection(db_path)
    create_tables(conn)
    conn.close()
    # Step 8A: alert IDs that are being generated right now, so a double click cannot start a 2nd run.
    app.config["GENERATING"] = set()
    generating_lock = threading.Lock()

    def db():
        conn = get_connection(app.config["DB_PATH"])
        conn.row_factory = lambda cur, row: {c[0]: row[i] for i, c in enumerate(cur.description)}
        return conn

    def audit(action, target="", details=""):
        user = session.get("user", {}).get("username", "(anonymous)")
        write_audit(app.config["DB_PATH"], user, action, target, details)

    # ---------- security: login required + form tokens ----------

    @app.before_request
    def require_login_and_token():
        if request.endpoint in ("login", "static"):
            pass
        elif "user" not in session:
            return redirect(url_for("login", next=request.path))
        if request.method == "POST" and app.config["CSRF_ENABLED"]:
            # Every form carries a secret token, so other websites cannot submit forms as you.
            # (A missing token must fail too - "nothing" must never match "nothing".)
            expected = session.get("csrf_token")
            if not expected or request.form.get("csrf_token") != expected:
                abort(400, "Form token missing or wrong. Reload the page and try again.")

    @app.context_processor
    def template_helpers():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_hex(16)
            return session["csrf_token"]
        return {"csrf_token": csrf_token, "current_user": session.get("user"), "ROLES": ROLES,
                "GENERATE_ALERT_STATUSES": GENERATE_ALERT_STATUSES}

    def analyst_only(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if session.get("user", {}).get("role") != "analyst":
                abort(403, "Only an analyst can do this.")
            return view(*args, **kwargs)
        return wrapper

    def has_draft(alert_id):
        """Step 8A: True if the alert already has a draft (used for the "generate a new one?" question)."""
        conn = db()
        row = conn.execute(f"SELECT 1 FROM reports WHERE alert_id = ? AND status IN "
                           f"({','.join('?' * len(DRAFT_STATUSES))}) LIMIT 1", (alert_id, *DRAFT_STATUSES)).fetchone()
        conn.close()
        return row is not None

    # ---------- login / logout ----------

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            username = request.form.get("username", "")
            conn = get_connection(app.config["DB_PATH"])  # plain rows (tuples) for check_login
            user = check_login(conn, username, request.form.get("password", ""))
            conn.close()
            if user is None:
                write_audit(app.config["DB_PATH"], username or "(blank)", "login_failed")
                flash("Wrong username or password.", "error")
                return render_template("login.html"), 401
            session.clear()
            session["user"] = user
            audit("login", details=f"role={user['role']}")
            next_page = request.args.get("next", "")
            return redirect(next_page if next_page.startswith("/") else url_for("alerts"))
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        audit("logout")
        session.clear()
        return redirect(url_for("login"))

    # ---------- alert intake ----------

    @app.route("/")
    def alerts():
        conn = db()
        rows = conn.execute("""
            SELECT a.alert_id, a.alert_type, a.raised_at, a.status, a.risk_score, c.full_name, c.customer_id
            FROM alerts a JOIN customers c ON c.customer_id = a.customer_id
            ORDER BY a.alert_id""").fetchall()
        # Fix F-13 (compliance walk-through): list EVERY report of an alert, newest first.
        # Showing only the newest one hid good drafts behind a later failed try.
        reports_by_alert = {}
        for r in conn.execute("SELECT report_id, alert_id, status, decision_reason FROM reports "
                              "ORDER BY report_id DESC"):
            reports_by_alert.setdefault(r["alert_id"], []).append(r)
        # Step 8C: the errors of each report's LAST try, for the one-line "why" under the badge.
        last_errors = {}
        for run in conn.execute("SELECT report_id, errors_json FROM loop_runs WHERE report_id IS NOT NULL "
                                "ORDER BY attempt_no, run_id"):
            last_errors[run["report_id"]] = json.loads(run["errors_json"]) if run["errors_json"] else []
        conn.close()
        for reports in reports_by_alert.values():
            for r in reports:
                r["reason"] = _short_reason(r, last_errors.get(r["report_id"], []))
        for row in rows:
            row["reports"] = reports_by_alert.get(row["alert_id"], [])
            row["has_draft"] = any(r["status"] in DRAFT_STATUSES for r in row["reports"])

        # Step 8A: search (alert ID or customer name) and filters (status, fraud type) from the address bar,
        # e.g. /?q=rohan&status=open&type=account_takeover. The dropdowns offer every value that exists.
        q = request.args.get("q", "").strip()
        status = request.args.get("status", "").strip()
        fraud_type = request.args.get("type", "").strip()
        statuses = sorted({row["status"] for row in rows})
        types = sorted({row["alert_type"] for row in rows})
        shown = [row for row in rows
                 if (not q or q.lower() in row["alert_id"].lower() or q.lower() in row["full_name"].lower())
                 and (not status or row["status"] == status)
                 and (not fraud_type or row["alert_type"] == fraud_type)]
        return render_template("alerts.html", alerts=shown, total=len(rows), q=q, status=status,
                               fraud_type=fraud_type, statuses=statuses, types=types,
                               any_draft=any(row["has_draft"] for row in shown))

    @app.route("/alerts/<alert_id>")
    def case_page(alert_id):
        """Step 8A: the case page - everything about ONE alert, read-only. Nothing is generated here."""
        case = collect_case(alert_id, db_path=app.config["DB_PATH"])  # only this alert's records
        if not case["ok"]:
            abort(404, case["error"])
        return render_template("case.html", case=case, timeline=build_timeline(case),
                               any_draft=has_draft(case["alert_id"]))

    @app.route("/alerts/<alert_id>/generate", methods=["POST"])
    @analyst_only
    def generate(alert_id):
        back = url_for("case_page", alert_id=alert_id) if request.form.get("back") == "case" else url_for("alerts")
        case = collect_case(alert_id, db_path=app.config["DB_PATH"])
        if not case["ok"]:
            flash(case["error"], "error")
            return redirect(url_for("alerts"))
        alert_id = case["alert_id"]

        # Step 8B: refused on the server too, not only by hiding the button.
        alert_status = case["alert"]["status"]
        if alert_status not in GENERATE_ALERT_STATUSES:
            audit("generate_refused", alert_id, f"alert status is '{alert_status}'")
            abort(409, CLOSED_ALERT_MESSAGE.format(status=alert_status))

        # Step 8A: only ONE run per alert at a time, checked here on the server (not only by the button),
        # so a double click or a second tab cannot create two reports for the same alert at once.
        with generating_lock:
            busy = alert_id in app.config["GENERATING"] or _generating_in_db(app.config["DB_PATH"], alert_id)
            if not busy:
                app.config["GENERATING"].add(alert_id)
        if busy:
            audit("generate_refused", alert_id, "a report for this alert is already being generated")
            abort(409, f"A report for {alert_id} is already being generated. Wait for it to finish, "
                       "then reload the page.")
        try:
            model_call = app.config["MODEL_FACTORY"](case)
            result = run_report_loop(alert_id, model_call=model_call, db_path=app.config["DB_PATH"],
                                     runs_dir=app.config["RUNS_DIR"])
        finally:
            with generating_lock:
                app.config["GENERATING"].discard(alert_id)

        audit("generate_report", result.get("report_id") or alert_id,
              f"alert={alert_id} status={result['status']} attempts={len(result['attempts'])}")
        message = {
            "passed": ("Checks PASSED. The report is a DRAFT and needs your review and approval.", "ok"),
            "needs_manual_attention": ("NEEDS MANUAL ATTENTION: some checks still failed after 3 tries. "
                                       "See the warning box.", "warn"),
            "error": (f"ERROR: the report could not be generated, and no report was saved. "
                      f"{_first_error(result)} You can try again.", "error"),
        }[result["status"]]
        flash(*message)
        if result.get("report_id"):
            return redirect(url_for("review", report_id=result["report_id"]))
        return redirect(back)   # failed run: back to the page the analyst came from, button usable again

    # ---------- review screen ----------

    def load_report(report_id):
        conn = db()
        report = conn.execute("SELECT * FROM reports WHERE report_id = ?", (report_id,)).fetchone()
        conn.close()
        if report is None:
            abort(404, f"Report {report_id} not found.")
        return report

    def load_sections(report, case):
        """The current section texts. Built from the claims the first time the report is opened."""
        if report["sections_json"]:
            return json.loads(report["sections_json"])
        if not report["report_json"]:
            return None
        sections = build_sections(json.loads(report["report_json"]), case)
        save_report(report["report_id"], sections_json=json.dumps(sections))
        return sections

    def save_report(report_id, **fields):
        fields["updated_at"] = _now()
        conn = db()
        conn.execute(f"UPDATE reports SET {', '.join(f'{k} = ?' for k in fields)} WHERE report_id = ?",
                     (*fields.values(), report_id))
        conn.commit()
        conn.close()

    def latest_errors(report_id):
        conn = db()
        row = conn.execute("SELECT errors_json FROM loop_runs WHERE report_id = ? ORDER BY attempt_no DESC "
                           "LIMIT 1", (report_id,)).fetchone()
        conn.close()
        return json.loads(row["errors_json"]) if row and row["errors_json"] else []

    @app.route("/review/<report_id>")
    def review(report_id):
        report = load_report(report_id)
        # Evidence comes ONLY from this report's own alert.
        case = collect_case(report["alert_id"], db_path=app.config["DB_PATH"])
        if not case["ok"]:
            abort(404, case["error"])
        sections = load_sections(report, case)
        report = load_report(report_id)  # re-read (sections_json may have just been saved)
        failed = latest_errors(report_id) if report["status"] in ("needs_manual_attention", "error") else []
        for e in failed:   # Step 8C: plain words next to each check name
            e["plain"] = explain(e["check"])

        conn = db()
        feedback = conn.execute("SELECT * FROM analyst_feedback WHERE report_id = ? ORDER BY feedback_id DESC",
                                (report_id,)).fetchall()
        conn.close()
        # Step 8C: who rejected it, when and in which category (saved with the rejection as feedback).
        rejection = None
        if report["status"] == "rejected":
            rejection = next((f for f in feedback if f["section"] == "whole_report"), None)

        template = load_template()
        return render_template(
            "review.html", report=report, case=case, failed=failed, feedback=feedback, rejection=rejection,
            report_html=render_report_html(report, sections, case) if sections else None,
            sections=sections, timeline=build_timeline(case), records=case_records(case),
            can_edit=session["user"]["role"] == "analyst" and report["status"] in EDITABLE_STATUSES,
            can_file=session["user"]["role"] == "analyst" and report["status"] == "approved",
            any_edited=bool(sections) and any(s["edited"] for s in sections.values()),
            categories=FEEDBACK_CATEGORIES, risk_ratings=template["risk_ratings"],
            actions=template["recommended_actions"])

    # ---------- actions (analyst only) ----------

    def editable_report(report_id):
        report = load_report(report_id)
        if report["status"] not in EDITABLE_STATUSES:
            abort(409, f"Report {report_id} is '{report['status']}' and can no longer be changed.")
        return report

    def save_feedback(report, section, before, after, category, reason):
        conn = db()
        conn.execute("INSERT INTO analyst_feedback (report_id, alert_id, analyst_name, section, original_text, "
                     "edited_text, reason, category, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (report["report_id"], report["alert_id"], session["user"]["username"], section, before,
                      after, reason, category, _now()))
        conn.commit()
        conn.close()

    @app.route("/review/<report_id>/edit", methods=["POST"])
    @analyst_only
    def edit_section(report_id):
        report = editable_report(report_id)
        case = collect_case(report["alert_id"], db_path=app.config["DB_PATH"])
        sections = load_sections(report, case) or abort(409, "This report has no draft to edit.")
        section_id = request.form.get("section_id", "")
        new_text = request.form.get("new_text", "").strip()
        category = request.form.get("category", "")
        reason = request.form.get("reason", "").strip()

        if section_id not in sections:
            return _refuse(report_id, "Choose a section to edit.")
        if category not in FEEDBACK_CATEGORIES:
            return _refuse(report_id, "Choose a category for your change.")
        if not reason:
            return _refuse(report_id, "Write a short reason for your change.")
        before = sections[section_id]["text"]
        if not new_text or new_text == before:
            return _refuse(report_id, "The section text was not changed.")

        sections[section_id].update({"text": new_text, "edited": True, "edited_by": session["user"]["username"],
                                     "edited_at": _now(), "recheck": None})
        new_status = "in_review" if report["status"] == "draft" else report["status"]
        save_report(report_id, sections_json=json.dumps(sections), version=report["version"] + 1, status=new_status)
        save_feedback(report, section_id, before, new_text, category, reason)
        audit("edit_section", report_id, f"section={section_id} category={category}")
        flash(f"Section saved as your own text. It is NOT re-checked automatically - use "
              f"'Re-run checks on my edits'.", "warn")
        return redirect(url_for("review", report_id=report_id))

    @app.route("/review/<report_id>/recheck", methods=["POST"])
    @analyst_only
    def recheck_edits(report_id):
        report = editable_report(report_id)
        case = collect_case(report["alert_id"], db_path=app.config["DB_PATH"])
        sections = load_sections(report, case) or {}
        total_problems, checked = 0, 0
        for section in sections.values():
            if section["edited"]:
                section["recheck"] = check_edited_text(section["text"], case, app.config["DB_PATH"])
                total_problems += len(section["recheck"]["problems"])
                checked += 1
        save_report(report_id, sections_json=json.dumps(sections))
        audit("recheck_edits", report_id, f"sections={checked} problems={total_problems}")
        if not checked:
            flash("No edited sections to check.", "warn")
        else:
            flash(f"Checked {checked} edited section(s): {total_problems} problem(s) found.",
                  "warn" if total_problems else "ok")
        return redirect(url_for("review", report_id=report_id))

    @app.route("/review/<report_id>/reject", methods=["POST"])
    @analyst_only
    def reject(report_id):
        report = editable_report(report_id)
        reason = request.form.get("reason", "").strip()
        category = request.form.get("category", "")
        if not reason:
            return _refuse(report_id, "A reason is required to reject a report.")
        if category not in FEEDBACK_CATEGORIES:
            return _refuse(report_id, "Choose a category for the rejection.")
        case = collect_case(report["alert_id"], db_path=app.config["DB_PATH"])
        sections = load_sections(report, case) or {}
        whole_text = "\n\n".join(f"{s['title']}\n{s['text']}" for s in sections.values())
        save_report(report_id, status="rejected", decision_reason=reason)
        save_feedback(report, "whole_report", whole_text, "(report rejected)", category, reason)
        audit("reject_report", report_id, f"category={category} reason={reason[:200]}")
        flash("Report rejected. You can generate a new draft from the alert list.", "warn")
        return redirect(url_for("review", report_id=report_id))

    @app.route("/review/<report_id>/approve", methods=["POST"])
    @analyst_only
    def approve(report_id):
        report = editable_report(report_id)
        template = load_template()
        rating = request.form.get("risk_rating", "")
        action = request.form.get("final_action", "")
        if rating not in template["risk_ratings"]:
            return _refuse(report_id, "Choose your own risk rating before approving.")
        if action not in template["recommended_actions"]:
            return _refuse(report_id, "Choose your own recommended action before approving.")
        if report["status"] == "needs_manual_attention" and request.form.get("manual_ack") != "yes":
            return _refuse(report_id, "This report failed checks. Tick 'I have checked the errors manually' "
                                      "to approve it.")
        save_report(report_id, status="approved", final_risk_rating=rating, final_action=action,
                    decision_reason=request.form.get("note", "").strip() or None,
                    approved_by=session["user"]["username"], approved_at=_now())
        audit("approve_report", report_id, f"risk={rating} action={action}")
        flash("Report APPROVED by you. It can now be filed.", "ok")
        return redirect(url_for("review", report_id=report_id))

    @app.route("/review/<report_id>/file", methods=["POST"])
    @analyst_only
    def file_report(report_id):
        report = load_report(report_id)
        if report["status"] != "approved" or not report["approved_at"]:
            return _refuse(report_id, "Only an approved report can be filed.")
        # Report and alert are changed together: both or neither. The database rule (Step 8A) refuses
        # "filed" for an alert without an approved report, even if this code had a mistake.
        conn = db()
        try:
            now = _now()
            conn.execute("UPDATE reports SET status = 'filed', filed_at = ?, updated_at = ? WHERE report_id = ?",
                         (now, now, report_id))
            conn.execute("UPDATE alerts SET status = 'filed' WHERE alert_id = ?", (report["alert_id"],))
            conn.commit()
        except sqlite3.IntegrityError as error:
            conn.rollback()
            return _refuse(report_id, f"Not filed: {error}")
        finally:
            conn.close()
        audit("file_report", report_id)
        flash("Report FILED.", "ok")
        return redirect(url_for("review", report_id=report_id))

    # ---------- export (Step 8): any logged-in role, always audited ----------

    @app.route("/review/<report_id>/export")
    def export(report_id):
        fmt = request.args.get("format", "pdf")
        kind = request.args.get("kind", "full")
        try:
            data, filename, mimetype = export_report(report_id, fmt, kind, db_path=app.config["DB_PATH"],
                                                     exported_by=session["user"]["username"])
        except ExportError as error:
            abort(404 if "not found" in str(error) else 400, str(error))
        audit("export_report", report_id, f"format={fmt} kind={kind} file={filename}")
        return send_file(io.BytesIO(data), mimetype=mimetype, as_attachment=True, download_name=filename)

    # ---------- metrics (Step 8): compliance head and admin only ----------

    @app.route("/metrics")
    def metrics():
        if session["user"]["role"] not in ("compliance_head", "admin"):
            abort(403, "Only the compliance head and admin can see the metrics page.")
        audit("view_metrics")
        return render_template("metrics.html", m=calculate_metrics(app.config["DB_PATH"]), NO_DATA=NO_DATA)

    # ---------- audit log (Step 8A): admin only ----------

    @app.route("/audit")
    def audit_log_page():
        if session["user"]["role"] != "admin":
            abort(403, "Only the admin can see the audit log.")
        conn = db()
        rows = conn.execute("SELECT * FROM audit_log ORDER BY audit_id DESC LIMIT 300").fetchall()
        total = conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"]
        conn.close()
        audit("view_audit_log")
        return render_template("audit.html", rows=rows, total=total)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    def show_error(error):
        return render_template("error.html", error=error), error.code

    return app


INTERRUPTED_NOTE = "interrupted: the app stopped while this report was being drafted"


def mark_interrupted_reports(db_path=None):
    """Fix F-14: when the app STARTS, no report can still be drafting, so any report left on
    'generating' was interrupted (app or computer stopped mid-draft). Mark it 'error' so it does not
    look busy forever, and audit-log it. Returns the report IDs that were changed."""
    conn = get_connection(db_path)
    stuck = [r[0] for r in conn.execute("SELECT report_id FROM reports WHERE status = 'generating'")]
    for report_id in stuck:
        conn.execute("UPDATE reports SET status = 'error', decision_reason = ?, updated_at = ? "
                     "WHERE report_id = ?", (INTERRUPTED_NOTE, _now(), report_id))
    conn.commit()
    conn.close()
    for report_id in stuck:
        write_audit(db_path, "system", "mark_interrupted", report_id, INTERRUPTED_NOTE)
    return stuck


def _refuse(report_id, message):
    """Send the analyst back to the review page with a clear message (nothing is saved)."""
    flash(message, "error")
    return redirect(url_for("review", report_id=report_id)), 303


def _generating_in_db(db_path, alert_id):
    """True if a report of this alert is still marked 'generating' (a run in progress)."""
    conn = get_connection(db_path)
    row = conn.execute("SELECT 1 FROM reports WHERE alert_id = ? AND status = 'generating' LIMIT 1",
                       (alert_id,)).fetchone()
    conn.close()
    return row is not None


def _shorten(text, limit=80):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _short_reason(report, errors):
    """Step 8C: one line saying WHY a report is rejected / needs attention / failed ('' for other statuses).
    errors = the errors of the report's last try (from loop_runs)."""
    status = report["status"]
    if status == "rejected":
        return "Reason: " + _shorten(report.get("decision_reason") or "(no reason saved)")
    if status == "needs_manual_attention":
        names = list(dict.fromkeys(e["check"] for e in errors))   # unique, in order
        if not names:
            return "Some checks failed after 3 tries."
        n = len(names)
        return f"{n} check{'s' if n > 1 else ''} failed: " + _shorten(", ".join(short_label(c) for c in names))
    if status == "error":
        cause = errors[0]["message"] if errors else (report.get("decision_reason") or "no model answer was recorded")
        return "Not generated: " + _shorten(cause)
    return ""


def _first_error(result):
    errors = result.get("errors") or []
    return errors[0]["message"] if errors else result.get("error", "")


def _now():
    return datetime.now().isoformat(timespec="seconds")


if __name__ == "__main__":
    application = create_app()
    if not os.getenv("FLASK_SECRET_KEY") or os.getenv("FLASK_SECRET_KEY", "").startswith("paste-"):
        print("Note: FLASK_SECRET_KEY is not set in .env, so you will be logged out when the app restarts.")
    interrupted = mark_interrupted_reports()
    if interrupted:
        print(f"Marked as interrupted (status 'error'): {', '.join(interrupted)}")
    print("Open http://127.0.0.1:5000 in your browser. Press Ctrl+C to stop.")
    application.run(host="127.0.0.1", port=5000, debug=False)
