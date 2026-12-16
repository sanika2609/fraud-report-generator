"""
run_loop.py - runs the report check loop for one alert and prints every attempt.

Run from the project folder:
    .\\.venv\\Scripts\\python app/run_loop.py A-1001                     real model (needs .env)
    .\\.venv\\Scripts\\python app/run_loop.py A-1001 --tamper            real model, one number changed on purpose
    .\\.venv\\Scripts\\python app/run_loop.py A-1001 --offline           fake model (no key, no cost)
    .\\.venv\\Scripts\\python app/run_loop.py A-1001 --offline --tamper  see the whole loop for free
"""

import argparse
import sys
import textwrap

from collector import collect_case
from fake_model import make_fake_model
from loop import MAX_ATTEMPTS, run_report_loop


def print_attempt(info):
    """Called by the loop after each attempt."""
    label = {"passed": "PASSED", "retry": "FAILED -> sending the errors back to the model",
             "needs_manual_attention": "FAILED -> no tries left",
             "model_error": "MODEL ERROR -> stopping"}[info["result"]]
    print(f"\n--- Attempt {info['attempt_no']} of {MAX_ATTEMPTS} ({info['prompt_version']}, "
          f"{info['duration_seconds']:.1f}s): {label}")
    if info.get("tamper_note"):
        print(f"    !! {info['tamper_note']}")
    if info["checks_passed"] is not None:
        print(f"    checks passed: {info['checks_passed']}, failed: {info['checks_failed']}"
              + (f" ({', '.join(info['failed_checks'])})" if info["failed_checks"] else ""))
    for e in info["errors"]:
        print(textwrap.fill(f"[{e['check']}] {e['message']}", width=100,
                            initial_indent="    - ", subsequent_indent="      "))


def main():
    parser = argparse.ArgumentParser(description="Run the report check loop for one alert.")
    parser.add_argument("alert_id", help="e.g. A-1001")
    parser.add_argument("--tamper", action="store_true", help="change one number after attempt 1 on purpose")
    parser.add_argument("--offline", action="store_true", help="use the fake model (no API key, no cost)")
    args = parser.parse_args()

    model_call = None
    if args.offline:
        case = collect_case(args.alert_id)
        if not case["ok"]:
            print("ERROR:", case["error"])
            sys.exit(1)
        model_call = make_fake_model(case)
        print("Using the FAKE offline model (rules, not AI) - for demos and tests only.")

    print(f"Running the check loop for {args.alert_id.upper()} (max {MAX_ATTEMPTS} attempts)"
          + (" with TAMPER mode" if args.tamper else "") + " ...")
    result = run_report_loop(args.alert_id, model_call=model_call, tamper=args.tamper, on_attempt=print_attempt)

    if "report_id" not in result:
        print("ERROR:", result.get("error"))
        sys.exit(1)

    print("\n" + "=" * 70)
    status = {"passed": "PASSED - saved as a DRAFT for analyst review",
              "needs_manual_attention": "NEEDS MANUAL ATTENTION",
              "error": "ERROR - the loop could not run"}[result["status"]]
    print(f"FINAL STATUS: {status}")
    print(f"Report: {result['report_id'] or '(none kept - the run produced no readable report)'}   "
          f"Attempts: {len(result['attempts'])}")
    if result["status"] == "needs_manual_attention":
        print(f"Failed checks kept: {', '.join(result['failed_checks'])} "
              f"({len(result['errors'])} errors, see above)")
    print(f"Files: {result['run_dir']}")


if __name__ == "__main__":
    main()
