"""
show_feedback.py - lists recent analyst feedback (Loop B), grouped by section and category,
so the team can see what keeps being corrected.

It ONLY reports. It never changes a template, prompt or check automatically -
people decide what to improve.

Run from the project folder:
    .\\.venv\\Scripts\\python app/show_feedback.py              (last 50 changes)
    .\\.venv\\Scripts\\python app/show_feedback.py --limit 200
"""

import argparse
import sqlite3
import textwrap
from collections import Counter

from db_setup import get_connection

CATEGORY_NAMES = {"wrong_figure": "Wrong figure", "missing_detail": "Missing detail", "wording": "Wording",
                  "format": "Format", "other": "Other"}


def load_feedback(limit, db_path=None):
    conn = get_connection(db_path)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM analyst_feedback ORDER BY feedback_id DESC LIMIT ?", (limit,))]
    conn.close()
    return rows


def summarise(rows):
    """Counts per section, per category, and per (section, category)."""
    return {
        "by_section": Counter(r["section"] for r in rows),
        "by_category": Counter(r["category"] for r in rows),
        "by_pair": Counter((r["section"], r["category"]) for r in rows),
    }


def main():
    parser = argparse.ArgumentParser(description="Show recent analyst feedback.")
    parser.add_argument("--limit", type=int, default=50, help="how many recent changes to include")
    args = parser.parse_args()

    rows = load_feedback(args.limit)
    if not rows:
        print("No analyst feedback yet. Edit or reject a report in the web app first.")
        return
    s = summarise(rows)

    print(f"ANALYST FEEDBACK - last {len(rows)} change(s)")
    print("\nMost corrected sections:")
    for section, n in s["by_section"].most_common():
        print(f"  {n:>3}  {section}")
    print("\nBy category:")
    for category, n in s["by_category"].most_common():
        print(f"  {n:>3}  {CATEGORY_NAMES.get(category, category)}")
    print("\nSection + category:")
    for (section, category), n in s["by_pair"].most_common():
        print(f"  {n:>3}  {section:<26} {CATEGORY_NAMES.get(category, category)}")

    print("\nRecent changes (newest first):")
    for r in rows:
        print(f"\n[{r['created_at']}] {r['report_id']} ({r['alert_id']}) by {r['analyst_name']}: "
              f"{r['section']} - {CATEGORY_NAMES.get(r['category'], r['category'])}")
        print(textwrap.fill(f"Reason: {r['reason']}", width=100, initial_indent="    ", subsequent_indent="    "))
        if r["section"] != "whole_report":
            print(textwrap.fill(f"Before: {r['original_text'][:300]}", width=100, initial_indent="    ",
                                subsequent_indent="      "))
            print(textwrap.fill(f"After:  {r['edited_text'][:300]}", width=100, initial_indent="    ",
                                subsequent_indent="      "))

    print("\nThis is a report only. Nothing was changed. Use it to decide which template, prompt or check "
          "to improve.")


if __name__ == "__main__":
    main()
