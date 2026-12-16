"""
run_flow_and_security.py - Phase 4, groups e (analyst flow), f (security and control) and test G-2.

It drives the REAL running web app over HTTP, like a browser would, and checks the database afterwards.
Start the app first in another PowerShell window (offline model if there is no Gemini key):
    $env:MODEL_PROVIDER = "offline"
    .\\.venv\\Scripts\\python app/web.py
Then run:
    .\\.venv\\Scripts\\python tests/phase4/run_flow_and_security.py

Results are printed and saved to test_results/flow_security.json; exported files go to test_results/exports/.
G-2 sends ONE request with a made-up key to the real Gemini address (needs internet). It never reads .env.
"""

import io
import json
import re
import sqlite3
import sys
from pathlib import Path

import requests
from docx import Document
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "checks")]
BASE = "http://127.0.0.1:5000"
DB = ROOT / "data" / "fraud_poc.db"
OUT = ROOT / "test_results"
DRAFT = "DRAFT - NOT APPROVED"
results = []


def record(test_id, passed, detail):
    results.append({"id": test_id, "result": "PASS" if passed else "FAIL", "detail": detail})
    print(f"{test_id:<6} {'PASS' if passed else 'FAIL'}  {detail}")


def db(sql, params=()):
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(sql, params)]
    conn.close()
    return rows


def token(html):
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
    return match.group(1) if match else ""


def flash(html):
    match = re.search(r'class="flash flash-\w+">([^<]+)', html)
    return match.group(1).strip() if match else ""


def login(username, password):
    s = requests.Session()
    page = s.get(f"{BASE}/login")
    s.post(f"{BASE}/login", data={"username": username, "password": password, "csrf_token": token(page.text)})
    return s


def post(session, path, data=None):
    # Cycle 1 fix (F-1): take the form token from the login page, which has a form for EVERY role.
    # (The alert list has no forms for compliance head/admin, so it gave an empty token.)
    page = session.get(f"{BASE}/login")
    return session.post(f"{BASE}{path}", data={**(data or {}), "csrf_token": token(page.text)})


def generate(session, alert_id):
    response = post(session, f"/alerts/{alert_id}/generate")
    return response.url.rsplit("/", 1)[-1], response


def pdf_pages(data):
    return [p.extract_text() for p in PdfReader(io.BytesIO(data)).pages]


def main():
    (OUT / "exports").mkdir(parents=True, exist_ok=True)
    try:
        requests.get(f"{BASE}/login", timeout=3)
    except requests.ConnectionError:
        print("The web app is not running. Start it first (see the top of this file).")
        sys.exit(1)

    # ---------- f. S-1: not logged in ----------
    anon = requests.Session()
    paths = ["/", "/review/RPT-0001", "/metrics", "/review/RPT-0001/export?format=pdf"]
    redirected = all("/login" in anon.get(f"{BASE}{p}", allow_redirects=False).headers.get("Location", "")
                     for p in paths)
    post_redirect = "/login" in anon.post(f"{BASE}/alerts/A-1001/generate",
                                          allow_redirects=False).headers.get("Location", "")
    record("S-1", redirected and post_redirect, f"{len(paths)} pages + 1 action redirect to login")

    # ---------- e. A-1: login ----------
    audit_before = db("SELECT COALESCE(MAX(audit_id), 0) AS n FROM audit_log")[0]["n"]
    analyst = login("analyst1", "demo-analyst-1")
    home = analyst.get(f"{BASE}/")
    record("A-1", "Generate report" in home.text and "Demo Analyst One" in home.text,
           f"alert list shown after login (status {home.status_code})")

    # ---------- f. S-2: analyst cannot open metrics ----------
    record("S-2", analyst.get(f"{BASE}/metrics").status_code == 403, "analyst gets 403 on /metrics")

    # ---------- e. A-2: generate ----------
    rid, response = generate(analyst, "A-1002")
    report = db("SELECT * FROM reports WHERE report_id = ?", (rid,))
    runs = db("SELECT * FROM loop_runs WHERE report_id = ?", (rid,))
    record("A-2", bool(report) and len(runs) >= 1 and bool(flash(response.text)),
           f"{rid}: status {report[0]['status'] if report else '?'}, {len(runs)} loop run(s), "
           f"message: '{flash(response.text)}'")

    # ---------- e. A-3: review page ----------
    review = analyst.get(f"{BASE}/review/{rid}").text
    chips = review.count('class="chip"')
    record("A-3", chips > 0 and "Evidence for A-1002 only" in review and DRAFT in review,
           f"{chips} source-ID chips, evidence panel, DRAFT banner")

    # ---------- e. A-4: edit a section ----------
    new_text = ("The alert ID is A-1002. [A-1002]\n"
                "The IMPS daily limit was raised from 25,000 to 1,00,000 just before the transfers. [LOG-0204]")
    post(analyst, f"/review/{rid}/edit", {"section_id": "case_summary", "new_text": new_text,
                                          "category": "missing_detail", "reason": "Phase 4 test A-4"})
    fb = db("SELECT * FROM analyst_feedback WHERE report_id = ? ORDER BY feedback_id", (rid,))
    version = db("SELECT version, status FROM reports WHERE report_id = ?", (rid,))[0]
    page = analyst.get(f"{BASE}/review/{rid}").text
    record("A-4", len(fb) == 1 and fb[0]["edited_text"] == new_text and fb[0]["original_text"]
           and version["version"] == 2 and "not re-checked by the tally checks" in page,
           f"feedback row saved (before {len(fb[0]['original_text']) if fb else 0} chars / after), "
           f"version {version['version']}, status {version['status']}, notice shown")

    # ---------- e. A-5: re-run checks on edits ----------
    post(analyst, f"/review/{rid}/edit", {"section_id": "findings_risk_rating", "category": "wrong_figure",
                                          "reason": "Phase 4 test A-5",
                                          "new_text": "Total flagged debits were 52,000.00 INR. [TXN-0205]"})
    post(analyst, f"/review/{rid}/recheck")
    page = analyst.get(f"{BASE}/review/{rid}").text
    record("A-5", "Figure 52,000.00 does not match" in page and "no problems found" in page,
           "wrong figure flagged in one edit; the correct edit (A-4) shows no problems")

    # ---------- e. A-6: reject ----------
    post(analyst, f"/review/{rid}/reject", {"category": "wording", "reason": ""})
    refused = db("SELECT status FROM reports WHERE report_id = ?", (rid,))[0]["status"] != "rejected"
    post(analyst, f"/review/{rid}/reject", {"category": "wording", "reason": "Phase 4 test A-6"})
    rejected = db("SELECT status FROM reports WHERE report_id = ?", (rid,))[0]["status"] == "rejected"
    whole = db("SELECT * FROM analyst_feedback WHERE report_id = ? AND section = 'whole_report'", (rid,))
    record("A-6", refused and rejected and len(whole) == 1,
           "reject without reason refused; with reason -> rejected + feedback row")

    # ---------- e. A-7: approve a second report ----------
    rid2, _ = generate(analyst, "A-1004")
    post(analyst, f"/review/{rid2}/approve", {"risk_rating": "medium",
                                             "final_action": "Contact the customer to confirm the activity"})
    approved = db("SELECT * FROM reports WHERE report_id = ?", (rid2,))[0]
    record("A-7", approved["status"] == "approved" and approved["approved_by"] == "analyst1"
           and approved["approved_at"] and approved["final_risk_rating"] == "medium",
           f"{rid2}: approved by {approved['approved_by']} at {approved['approved_at']}")

    # ---------- e. A-8: export (draft and approved), saved for checking by eye ----------
    rid3, _ = generate(analyst, "A-1005")                       # stays a draft
    ok, notes = True, []
    for report_id, draft in [(rid3, True), (rid2, False)]:
        for fmt in ["pdf", "docx"]:
            for kind in ["full", "short"]:
                r = analyst.get(f"{BASE}/review/{report_id}/export?format={fmt}&kind={kind}")
                name = re.search(r'filename=([^;]+)', r.headers.get("Content-Disposition", "")).group(1).strip('"')
                (OUT / "exports" / name).write_bytes(r.content)
                if fmt == "pdf":
                    pages = pdf_pages(r.content)
                    marked = [DRAFT in p for p in pages]
                    good = all(marked) if draft else not any(marked)
                    if kind == "short" and len(pages) > 2:
                        good = False
                    notes.append(f"{name}: {len(pages)} page(s), DRAFT on {sum(marked)}")
                else:
                    doc = Document(io.BytesIO(r.content))
                    header = " ".join(p.text for p in doc.sections[0].header.paragraphs)
                    good = (DRAFT in header) == draft
                    notes.append(f"{name}: DRAFT in header = {DRAFT in header}")
                ok = ok and good and r.status_code == 200
    record("A-8", ok, "; ".join(notes))

    # ---------- e. A-9: file ----------
    post(analyst, f"/review/{rid2}/file")
    filed = db("SELECT status, filed_at FROM reports WHERE report_id = ?", (rid2,))[0]
    record("A-9", filed["status"] == "filed" and filed["filed_at"], f"{rid2}: {filed['status']} at {filed['filed_at']}")

    # ---------- e. A-10: audit log ----------
    actions = [r["action"] for r in db("SELECT action FROM audit_log WHERE audit_id > ? ORDER BY audit_id",
                                       (audit_before,))]
    needed = {"login", "generate_report", "edit_section", "recheck_edits", "reject_report", "approve_report",
              "export_report", "file_report"}
    missing = needed - set(actions)
    who = {r["username"] for r in db("SELECT username FROM audit_log WHERE audit_id > ?", (audit_before,))}
    record("A-10", not missing, f"{len(actions)} audit rows; all {len(needed)} action types present; users {sorted(who)}"
           + (f"; MISSING {sorted(missing)}" if missing else ""))

    # ---------- f. S-3: every unapproved report exports with DRAFT on every page ----------
    unapproved = [r["report_id"] for r in db("SELECT report_id FROM reports WHERE status NOT IN "
                                             "('approved', 'filed') AND report_json IS NOT NULL")]
    bad = []
    for report_id in unapproved:
        pages = pdf_pages(analyst.get(f"{BASE}/review/{report_id}/export?format=pdf&kind=full").content)
        if not all(DRAFT in p for p in pages):
            bad.append(report_id)
    record("S-3", not bad, f"{len(unapproved)} unapproved reports exported; DRAFT on every page"
           + (f"; FAILED: {bad}" if bad else ""))

    # ---------- f. S-4: the AI never approves ----------
    approvals = db("SELECT report_id, approved_by FROM reports WHERE status IN ('approved', 'filed')")
    audited = {r["target"]: r["username"] for r in db("SELECT target, username FROM audit_log "
                                                       "WHERE action = 'approve_report'")}
    roles = {r["username"]: r["role"] for r in db("SELECT username, role FROM users")}
    all_by_analyst = all(audited.get(a["report_id"]) == a["approved_by"] and roles.get(a["approved_by"]) == "analyst"
                         for a in approvals)
    code_hits = [f"{p.relative_to(ROOT)}" for p in (ROOT / "app").glob("*.py")
                 if re.search(r"status\s*=\s*\"approved\"", p.read_text(encoding="utf-8"))]
    record("S-4", all_by_analyst and code_hits in (["app\\web.py"], ["app/web.py"]),
           f"{len(approvals)} approved/filed report(s), each with an analyst's approve_report audit entry; "
           f"'approved' is set only in {code_hits}")

    # ---------- f. S-5: no other-alert data on any review screen ----------
    customers = db("SELECT customer_id, full_name, account_number FROM customers")
    leaks = []
    for r in db("SELECT report_id, alert_id FROM reports WHERE report_json IS NOT NULL"):
        page = analyst.get(f"{BASE}/review/{r['report_id']}").text
        own = db("SELECT customer_id FROM alerts WHERE alert_id = ?", (r["alert_id"],))[0]["customer_id"]
        expected = json.loads((ROOT / "data" / "expected" / f"{r['alert_id']}.json").read_text())
        for other in customers:
            if other["customer_id"] != own and (other["full_name"] in page or other["account_number"] in page):
                leaks.append(f"{r['report_id']}: {other['customer_id']}")
        leaks += [f"{r['report_id']}: {f}" for f in expected.get("forbidden_ids", []) if re.search(rf"\b{f}\b", page)]
    record("S-5", not leaks, f"checked every report's review page for other customers' names/accounts and "
                             f"forbidden IDs" + (f"; LEAKS: {leaks}" if leaks else ""))

    # ---------- f. S-7: form token ----------
    s7 = [analyst.post(f"{BASE}/alerts/A-1001/generate").status_code,
          analyst.post(f"{BASE}/alerts/A-1001/generate", data={"csrf_token": "wrong"}).status_code]
    record("S-7", s7 == [400, 400], f"missing token -> {s7[0]}, wrong token -> {s7[1]}")

    # ---------- f. S-8: compliance head and admin cannot approve; they can see metrics ----------
    codes = []
    for user, password in [("compliance1", "demo-compliance-1"), ("admin1", "demo-admin-1")]:
        s = login(user, password)
        codes.append((user, post(s, f"/review/{rid3}/approve", {"risk_rating": "low",
                      "final_action": "Continue monitoring the account"}).status_code,
                      s.get(f"{BASE}/metrics").status_code))
        if user == "compliance1":
            (OUT / "metrics_page.html").write_text(s.get(f"{BASE}/metrics").text, encoding="utf-8")
    still_draft = db("SELECT status FROM reports WHERE report_id = ?", (rid3,))[0]["status"] != "approved"
    record("S-8", all(c[1] == 403 and c[2] == 200 for c in codes) and still_draft,
           f"approve -> {[(c[0], c[1]) for c in codes]}; metrics -> {[(c[0], c[2]) for c in codes]}")

    # ---------- f. S-6: API key not in code or git ----------
    # Cycle 2 fix (F-5): the Cycle 1 version only looked for the old "AIza..." format and MISSED a real key
    # in .env.example. Now it searches for the ACTUAL configured key value (read through the app's own
    # settings, never printed) plus known key formats, in every text file except .env itself.
    import model_client
    real_key = model_client._settings()["api_key"]
    has_real_key = bool(real_key) and real_key != "paste-your-key-here" and len(real_key) >= 20
    key_patterns = [re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),           # older Google key format
                    re.compile(r"\bAQ\.[0-9A-Za-z_\-]{20,}")]          # newer Google key format
    skip = {".venv", "__pycache__", ".pytest_cache", "chroma"}
    hits, scanned = [], 0
    for p in ROOT.rglob("*"):
        if p.is_dir() or p.name == ".env" or any(part in skip for part in p.parts) or p.suffix in (".db", ".pdf", ".docx", ".sqlite3", ".bin"):
            continue
        scanned += 1
        text = p.read_text(encoding="utf-8", errors="ignore")
        if (has_real_key and real_key in text) or any(k.search(text) for k in key_patterns):
            hits.append(str(p.relative_to(ROOT)))
    ignored = ".env" in (ROOT / ".gitignore").read_text().splitlines()
    git = (ROOT / ".git").exists()
    record("S-6", not hits and ignored and has_real_key,
           f"{scanned} files scanned (incl. runs/ and test_results/) for the real key value "
           f"(configured: {has_real_key}) and 2 key formats; found in {hits or 'none'}; "
           f".env in .gitignore = {ignored}; git repository exists = {git}" + ("" if git else " (so 'not in git' is N/A)"))

    # ---------- g. G-2: bad API key against the real Gemini ----------
    import tempfile
    import model_client
    with tempfile.TemporaryDirectory() as tmp:
        fake_env = Path(tmp) / ".env"
        # Cycle 1 fix (F-2): a fake key that does NOT look like a Google key, so the key scan (S-6) stays clean.
        fake_env.write_text("MODEL_PROVIDER=gemini\nGEMINI_API_KEY=not-a-real-key-phase4\n"
                            "GEMINI_MODEL=gemini-3.8-flash\nMODEL_TIMEOUT_SECONDS=20\n")
        model_client.ENV_FILE = fake_env              # a temporary file - the real .env is never touched
        try:
            model_client.generate_text("Reply with the single word OK.")
            record("G-2", False, "no error was raised for a fake key")
        except model_client.ModelError as error:
            message = str(error)
            record("G-2", "rejected the API key" in message and "not-a-real-key-phase4" not in message,
                   f"message: '{message}'")
        except Exception as error:  # anything else is a crash
            record("G-2", False, f"crashed: {type(error).__name__}: {error}")

    (OUT / "flow_security.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    passed = sum(r["result"] == "PASS" for r in results)
    print(f"\n{passed} of {len(results)} passed. Saved to test_results/flow_security.json")


if __name__ == "__main__":
    main()
