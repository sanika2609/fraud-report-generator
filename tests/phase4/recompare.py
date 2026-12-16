"""
recompare.py - re-checks every SAVED end-to-end report against data/expected/ with the CURRENT
compare_expected.py, without calling the model again (used after fix F-7).

    .\\.venv\\Scripts\\python tests/phase4/recompare.py

Reads test_results/e2e_batch1/, e2e_batch2/ and e2e/ (batch 3 = files without a prefix, batch 4 = "b4_", batch 5 = "b5_" files). Writes test_results/e2e_recompared.json
and .csv, showing BOTH the result at run time and the result with the current rule. Nothing is overwritten.
"""

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "checks"), str(Path(__file__).resolve().parent)]
from compare_expected import compare  # noqa: E402

OUT = ROOT / "test_results"


def main():
    rows = []
    for folder, batch in [("e2e_batch1", "batch 1"), ("e2e_batch2", "batch 2"), ("e2e", None)]:
        for path in sorted((OUT / folder).glob("*.json"), key=lambda p: p.stat().st_mtime):
            this_batch = batch or {"b4_": "batch 4", "b5_": "batch 5"}.get(path.name[:3], "batch 3")
            saved = json.loads(path.read_text(encoding="utf-8"))
            row, result = saved["row"], saved["result"]
            now = compare(result.get("final_report"), row["case"])
            rows.append({"batch": this_batch, "run": row["run"], "case": row["case"], "status": row["status"],
                         "attempts": row["attempts"], "seconds": row["seconds"],
                         "first_draft_failed_checks": row["first_draft_failed_checks"],
                         "matched_at_run_time": row["matched_expected"], "matched_now": now["matched"],
                         "not_matched_now": {k: v for k, v in now["fields"].items() if v != "ok"},
                         "info": now["info"], "error": row.get("error", "")})
    (OUT / "e2e_recompared.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    with open(OUT / "e2e_recompared.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["run"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "not_matched_now": json.dumps(r["not_matched_now"]), "info": json.dumps(r["info"])})
    for r in rows:
        print(f"{r['batch']:<8} {r['run']:<36} {r['status']:<23} at-run-time={r['matched_at_run_time']!s:<5} "
              f"now={r['matched_now']!s:<5} {r['not_matched_now'] or ''}")


if __name__ == "__main__":
    main()
