"""
run_e2e.py - Phase 4, group c (E-1...E-8) and group d (B-1...B-3) with the REAL model.

Runs every dummy case several times through run_report_loop() - the same function the web app's
"Generate report" button calls - and compares each final report with data/expected/ (compare_expected.py).

    .\\.venv\\Scripts\\python tests/phase4/run_e2e.py                 all 8 cases x 3 runs (fresh database first)
    .\\.venv\\Scripts\\python tests/phase4/run_e2e.py --runs 1 --cases A-1001   a quick single run

Rules (from the approved test plan):
  * the database is reloaded first, so the metrics page shows only these runs
  * a pause between runs (default 20 s)
  * a run stopped by Google being busy (429/503) is RECORDED AS IT HAPPENED (status "error"), then ONE extra
    run is made, labelled "re-run after 429/503". Both rows are kept.
Results: test_results/e2e_runs.json, test_results/e2e_runs.csv, test_results/e2e/<case>_run<n>.json
"""

import argparse
import csv
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "checks"), str(Path(__file__).resolve().parent)]

from compare_expected import compare  # noqa: E402
from db_setup import get_connection  # noqa: E402
from load_dummy_data import load_all_cases  # noqa: E402
from loop import run_report_loop  # noqa: E402
from model_client import get_model_info  # noqa: E402

ALL = ["A-1001", "A-1002", "A-1003", "A-1004", "A-1005", "A-1006", "A-1007", "A-1008"]
OUT = ROOT / "test_results"
BUSY = ("Rate limit reached", "server problem (HTTP 503)", "DAILY quota")


def one_run(alert_id, label):
    started = time.monotonic()
    result = run_report_loop(alert_id)                      # REAL model (model_client.generate_text)
    seconds = round(time.monotonic() - started, 1)
    comparison = compare(result.get("final_report"), alert_id)
    first = result["attempts"][0] if result.get("attempts") else {}
    row = {
        "run": label, "case": alert_id, "report_id": result.get("report_id"), "status": result["status"],
        "attempts": len(result.get("attempts", [])),
        "first_draft_failed_checks": ", ".join(first.get("failed_checks", [])) or "-",
        "final_failed_checks": ", ".join(result.get("failed_checks", [])) or "-",
        "seconds": seconds, "matched_expected": comparison["matched"],
        "fields": comparison["fields"], "info": comparison["info"],
        "error": (result.get("errors") or [{}])[0].get("message", "") if result["status"] == "error" else "",
    }
    (OUT / "e2e").mkdir(parents=True, exist_ok=True)
    (OUT / "e2e" / f"{label}.json").write_text(json.dumps({"row": row, "result": result}, indent=2,
                                                          ensure_ascii=False, default=str), encoding="utf-8")
    return row


def save(rows, batch=""):
    name = f"e2e_runs_{batch}" if batch else "e2e_runs"
    (OUT / f"{name}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(OUT / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        cols = ["run", "case", "report_id", "status", "attempts", "first_draft_failed_checks",
                "final_failed_checks", "seconds", "matched_expected", "error"]
        w = csv.DictWriter(f, fieldnames=cols + ["not_matched_fields"])
        w.writeheader()
        for r in rows:
            bad = {k: v for k, v in r["fields"].items() if v != "ok"}
            w.writerow({**{c: r[c] for c in cols}, "not_matched_fields": json.dumps(bad, ensure_ascii=False)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--cases", nargs="*", default=ALL)
    parser.add_argument("--pause", type=int, default=20, help="seconds between runs")
    parser.add_argument("--keep-db", action="store_true", help="do not reload the database first")
    parser.add_argument("--batch", default="", help="label added in front of each run name, e.g. b4 "
                                                     "(so a continued batch never overwrites saved runs)")
    args = parser.parse_args()

    if not args.keep_db:
        conn = get_connection()
        load_all_cases(conn)
        conn.close()
    print(f"E2E start {datetime.now():%Y-%m-%d %H:%M:%S}  model={get_model_info()['model']}  "
          f"cases={len(args.cases)} runs={args.runs}", flush=True)

    rows = []
    for alert_id in args.cases:
        e_id = f"E-{ALL.index(alert_id) + 1}"          # A-1001 -> E-1 ... A-1008 -> E-8
        for n in range(1, args.runs + 1):
            label = f"{args.batch + '_' if args.batch else ''}{e_id}.{n}_{alert_id}"
            row = one_run(alert_id, label)
            rows.append(row)
            save(rows, args.batch)
            print(f"{label}: {row['status']:<23} attempts={row['attempts']} first-draft-failed=[{row['first_draft_failed_checks']}] "
                  f"{row['seconds']}s matched={row['matched_expected']} {row['error'][:90]}", flush=True)
            if row["status"] == "error" and any(b in row["error"] for b in BUSY):
                time.sleep(60)                                            # wait, then ONE labelled re-run
                rerun = one_run(alert_id, f"{label}_rerun-after-busy")
                rows.append(rerun)
                save(rows, args.batch)
                print(f"{rerun['run']}: {rerun['status']:<23} attempts={rerun['attempts']} "
                      f"{rerun['seconds']}s matched={rerun['matched_expected']} {rerun['error'][:90]}", flush=True)
            time.sleep(args.pause)
    print(f"E2E end {datetime.now():%Y-%m-%d %H:%M:%S}  rows={len(rows)}", flush=True)


if __name__ == "__main__":
    main()

