"""
web_real_smoke.py - B-1...B-3 (and any case) through the RUNNING web app with the REAL model.

Logs in as analyst1, clicks "Generate report" (HTTP POST, exactly like the browser) for each case,
then compares the saved report with data/expected/ (compare_expected.py). Uses real Gemini quota.

    (app running:  .\\.venv\\Scripts\\python app/web.py)
    .\\.venv\\Scripts\\python tests/phase4/web_real_smoke.py A-1006 A-1007 A-1008
"""

import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "checks"), str(Path(__file__).resolve().parent)]
from compare_expected import compare  # noqa: E402

BASE = "http://127.0.0.1:5000"
DB = ROOT / "data" / "fraud_poc.db"


def main(cases):
    s = requests.Session()
    token = lambda: re.search(r'name="csrf_token" value="([^"]+)"', s.get(BASE + "/login").text).group(1)
    s.post(BASE + "/login", data={"username": "analyst1", "password": "demo-analyst-1", "csrf_token": token()})
    rows = []
    for alert_id in cases:
        started = time.monotonic()
        r = s.post(f"{BASE}/alerts/{alert_id}/generate", data={"csrf_token": token()}, timeout=900)
        seconds = round(time.monotonic() - started, 1)
        message = re.search(r'class="flash flash-\w+">([^<]+)', r.text)
        report_id = r.url.rsplit("/", 1)[-1] if "/review/" in r.url else None
        status, report, attempts = "no report", None, 0
        if report_id:
            c = sqlite3.connect(DB)
            status, report_json = c.execute("SELECT status, report_json FROM reports WHERE report_id = ?",
                                            (report_id,)).fetchone()
            attempts = c.execute("SELECT COUNT(*) FROM loop_runs WHERE report_id = ?", (report_id,)).fetchone()[0]
            c.close()
            report = json.loads(report_json) if report_json else None
        result = compare(report, alert_id)
        bad = {k: v for k, v in result["fields"].items() if v != "ok"}
        row = {"case": alert_id, "report_id": report_id, "http": r.status_code, "status": status,
               "attempts": attempts, "seconds": seconds, "matched_expected": result["matched"],
               "not_matched": bad, "message": message.group(1).strip() if message else ""}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        time.sleep(20)
    out = ROOT / "test_results" / "web_real_smoke.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:] or ["A-1006", "A-1007", "A-1008"])
