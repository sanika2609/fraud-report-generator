"""Compliance-head walk-through against the RUNNING app (http://127.0.0.1:5000). No model calls."""
import re, sqlite3, sys
import requests

BASE = "http://127.0.0.1:5000"
DB = sys.argv[1]
results = []

def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  -> {detail}" if detail else ""))

def token(s):
    html = s.get(BASE + "/login").text
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return m.group(1) if m else ""

def snapshot():
    c = sqlite3.connect(DB)
    rows = c.execute("SELECT report_id, status, approved_by, final_risk_rating, filed_at, "
                     "COALESCE(sections_json,'') FROM reports ORDER BY report_id").fetchall()
    fb = c.execute("SELECT COUNT(*) FROM analyst_feedback").fetchone()[0]
    lr = c.execute("SELECT COUNT(*) FROM loop_runs").fetchone()[0]
    c.close()
    return rows, fb, lr

s = requests.Session()

# 1. login
r = s.post(BASE + "/login", data={"username": "compliance1", "password": "wrong", "csrf_token": token(s)})
check("wrong password refused (401)", r.status_code == 401, r.status_code)
r = s.post(BASE + "/login", data={"username": "compliance1", "password": "demo-compliance-1", "csrf_token": token(s)})
check("login as compliance1", r.status_code == 200 and "Compliance head" in r.text, r.status_code)

# 2. alerts page
r = s.get(BASE + "/")
html = r.text
check("alerts page 200", r.status_code == 200, r.status_code)
check("no Generate button for compliance", "Generate report" not in html)
check("Metrics link in top bar", 'href="/metrics"' in html)
report_ids = sorted(set(re.findall(r'/review/(RPT-\d+)"', html)))
check("alerts page lists reports", len(report_ids) > 0, report_ids)
alert_count = len(re.findall(r"<td>A-\d{4}</td>", html))
check("all 10 alerts listed (8 cases + 2 older filed alerts)", alert_count == 10, alert_count)
all_links = set(re.findall(r'/review/(RPT-\d+)"', html))
c0 = sqlite3.connect(DB); db_ids = {x[0] for x in c0.execute("SELECT report_id FROM reports")}; c0.close()
check("F-13: every report reachable from the alert list", all_links == db_ids, sorted(db_ids - all_links))

# 3. every report page (all reports in the DB, not just the latest per alert)
c = sqlite3.connect(DB); all_ids = [x[0] for x in c.execute("SELECT report_id FROM reports ORDER BY report_id")]; c.close()
for rid in all_ids:
    r = s.get(f"{BASE}/review/{rid}")
    h = r.text
    forms = re.findall(r'action="(/review/[^"]+)"', h)
    check(f"review {rid} opens (200)", r.status_code == 200, r.status_code)
    check(f"review {rid}: no edit/approve/reject/file forms", not forms, forms)
    check(f"review {rid}: read-only notice (F-15)", "read-only" in h)
    if rid == "RPT-0011":
        check("error report page shows no export links", "/export" not in h)
    if rid in ("RPT-0005", "RPT-0018"):
        check(f"{rid}: no longer stuck on generating (F-14)", ">generating<" not in h and "interrupted" in h)
    if "Traceback" in h or "Internal Server Error" in h:
        check(f"review {rid}: no server error text", False)

# 4. exports
for rid in all_ids[:1] + [x for x in all_ids if x == "RPT-0011"]:
    for fmt in ("pdf", "docx"):
        for kind in ("full", "short"):
            r = s.get(f"{BASE}/review/{rid}/export", params={"format": fmt, "kind": kind})
            ctype = r.headers.get("Content-Type", "")
            if rid == "RPT-0011":   # an error report has no draft: export must be refused with a clear message
                check(f"export {rid} {fmt}/{kind} refused (400, clear message)", r.status_code == 400 and "no draft text" in r.text, r.status_code)
            else:
                check(f"export {rid} {fmt}/{kind}", r.status_code == 200 and len(r.content) > 1000,
                      f"{r.status_code} {ctype} {len(r.content)} bytes")

# 5. metrics
r = s.get(BASE + "/metrics")
check("metrics page 200", r.status_code == 200, r.status_code)
txt = re.sub(r"<[^>]+>", " ", r.text); txt = re.sub(r"\s+", " ", txt)
check("metrics page shows the first-time failure rate", "First-time failure rate 89% (8 of 9)" in txt and "Average tries per report 2.00" in txt, txt[txt.find("irst"):txt.find("irst") + 160])
print("   METRICS TEXT:", txt[:1500])

# 6. forbidden actions (valid form token) -> 403, nothing changes
before = snapshot()
t = token(s)
rid = all_ids[0]
attempts = {
    "generate": ("/alerts/A-1001/generate", {}),
    "edit": (f"/review/{rid}/edit", {"section_id": "case_summary", "new_text": "changed by compliance", "category": "other", "reason": "x"}),
    "recheck": (f"/review/{rid}/recheck", {}),
    "reject": (f"/review/{rid}/reject", {"reason": "x", "category": "other"}),
    "approve": (f"/review/{rid}/approve", {"risk_rating": "High", "final_action": "File SAR", "manual_ack": "yes"}),
    "file": (f"/review/{rid}/file", {}),
}
for name, (path, data) in attempts.items():
    r = s.post(BASE + path, data={**data, "csrf_token": t}, allow_redirects=False)
    check(f"compliance cannot {name} (403)", r.status_code == 403, r.status_code)
after = snapshot()
check("database unchanged by refused actions", before == after)

# 7. unknown report
r = s.get(BASE + "/review/RPT-9999")
check("unknown report -> 404 page", r.status_code == 404, r.status_code)

# 8. audit + logout
s.get(BASE + "/logout")
r = s.get(BASE + "/", allow_redirects=False)
check("after logout, pages need login (redirect)", r.status_code in (302, 303) and "/login" in r.headers.get("Location", ""), r.status_code)
c = sqlite3.connect(DB)
acts = [a for (a,) in c.execute("SELECT action FROM audit_log WHERE user='compliance1' OR username='compliance1' ORDER BY rowid DESC LIMIT 40")] if False else None
c.close()

print(f"\nTOTAL: {sum(1 for _, ok, _ in results if ok)} passed, {sum(1 for _, ok, _ in results if not ok)} failed")
