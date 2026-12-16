"""
metrics.py - calculates the quality numbers shown on the metrics page.

    calculate_metrics(db_path=None) -> dictionary of metrics

Sources: the loop_runs, reports and analyst_feedback tables. Nothing else.
Rule: if a number cannot be calculated (nothing to divide by, no rows yet), the value
is the text NO_DATA ("no data yet"). We never estimate, round up, or invent a number.
How each metric is calculated is explained in docs/03-development.md (Step 8).
"""

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from db_setup import get_connection

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "checks"))
from report_checks import CHECK_NAMES  # noqa: E402

NO_DATA = "no data yet"
REACHED_ANALYST = ("draft", "in_review", "needs_manual_attention", "approved", "rejected", "filed")


def calculate_metrics(db_path=None):
    conn = get_connection(db_path)
    conn.row_factory = sqlite3.Row
    runs = [dict(r) for r in conn.execute("SELECT * FROM loop_runs ORDER BY report_id, attempt_no")]
    reports = {r["report_id"]: dict(r) for r in conn.execute("SELECT * FROM reports")}
    feedback = [dict(r) for r in conn.execute("SELECT * FROM analyst_feedback")]
    conn.close()

    # Group the loop attempts by report.
    # Step 8A: runs that produced no report keep their attempts with an empty report_id. Each such run
    # is counted once (by its attempt 1) and kept out of the check numbers.
    attempts_by_report = defaultdict(list)
    runs_without_report = 0
    for run in runs:
        if run["report_id"] is None:
            runs_without_report += run["attempt_no"] == 1
            continue
        attempts_by_report[run["report_id"]].append(run)

    # Reports where the model could not be reached never had their checks run: keep them apart.
    checked = {rid: a for rid, a in attempts_by_report.items() if not any(x["result"] == "model_error" for x in a)}
    model_error_reports = len(attempts_by_report) - len(checked) + runs_without_report

    return {
        "reports_checked": len(checked),
        "model_error_reports": model_error_reports,
        "first_time_failure": _first_time_failure(checked),
        "tries": _tries(checked),
        "check_failures": _check_failures(checked),
        "time_to_draft": _time_to_draft(checked, reports),
        "edits": _edits(reports, feedback),
        "decisions": _decisions(reports),
    }


def _ratio(part, whole):
    return {"count": part, "of": whole, "rate": part / whole} if whole else NO_DATA


def _first_time_failure(checked):
    """Share of reports whose FIRST attempt failed at least one check."""
    failed_first = sum(1 for a in checked.values() if a[0]["result"] != "passed")
    return _ratio(failed_first, len(checked))


def _tries(checked):
    """Average attempts per report, and how many ended as needs manual attention."""
    if not checked:
        return NO_DATA
    total = sum(len(a) for a in checked.values())
    manual = sum(1 for a in checked.values() if a[-1]["result"] == "needs_manual_attention")
    return {"average": total / len(checked), "total_attempts": total,
            "needs_manual_attention": _ratio(manual, len(checked))}


def _check_failures(checked):
    """For each check: in how many attempts did it fail? (several errors in one attempt count once)"""
    attempts = [a for runs in checked.values() for a in runs]
    if not attempts:
        return NO_DATA
    counts = Counter()
    for attempt in attempts:
        failed = {e.get("check") for e in json.loads(attempt["errors_json"] or "[]")}
        counts.update(failed & set(CHECK_NAMES))
    rows = [{"check": name, "failed_attempts": counts[name]} for name in CHECK_NAMES]
    rows.sort(key=lambda r: (-r["failed_attempts"], CHECK_NAMES.index(r["check"])))
    return {"attempts": len(attempts), "rows": rows}


def _time_to_draft(checked, reports):
    """Seconds from clicking Generate (reports.created_at) to the last attempt finishing."""
    seconds = []
    for rid, attempts in checked.items():
        created = reports.get(rid, {}).get("created_at")
        finished = attempts[-1]["finished_at"]
        if created and finished:
            seconds.append((datetime.fromisoformat(finished) - datetime.fromisoformat(created)).total_seconds())
    if not seconds:
        return NO_DATA
    return {"average": sum(seconds) / len(seconds), "fastest": min(seconds), "slowest": max(seconds),
            "reports": len(seconds)}


def _edits(reports, feedback):
    """Share of reports (that reached the analyst) with at least one section edit; edits per section."""
    reached = [rid for rid, r in reports.items() if r["status"] in REACHED_ANALYST]
    edit_rows = [f for f in feedback if f["section"] != "whole_report"]  # rejections are not edits
    edited = {f["report_id"] for f in edit_rows} & set(reached)
    if not reached:
        return NO_DATA
    by_section = Counter(f["section"] for f in edit_rows)
    return {"edit_rate": _ratio(len(edited), len(reached)),
            "by_section": by_section.most_common() or NO_DATA}


def _decisions(reports):
    """Approved (incl. filed) vs rejected vs still waiting for a decision."""
    reached = [r for r in reports.values() if r["status"] in REACHED_ANALYST]
    if not reached:
        return NO_DATA
    approved = sum(1 for r in reached if r["status"] in ("approved", "filed"))
    rejected = sum(1 for r in reached if r["status"] == "rejected")
    return {"approved": approved, "rejected": rejected, "waiting": len(reached) - approved - rejected,
            "total": len(reached)}
