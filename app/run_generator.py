"""
run_generator.py - asks the model to draft claims for one alert and prints them.

Run from the project folder (needs a .env file with your Gemini key):
    python app/run_generator.py A-1001

The claims are NOT checked yet (that comes in Step 6), so treat them as unverified.
"""

import sys
import textwrap

from generator import generate_report_claims


def main():
    if len(sys.argv) != 2:
        print("Usage: python app/run_generator.py <alert_id>   e.g. python app/run_generator.py A-1001")
        sys.exit(1)

    print(f"Asking the model to draft claims for {sys.argv[1].upper()} ... (this can take a while)")
    result = generate_report_claims(sys.argv[1])

    if not result["ok"]:
        print("\nERROR:", result["error"])
        if "run_dir" in result:
            print("Run saved for inspection in:", result["run_dir"])
        sys.exit(1)

    report = result["claims"]
    print(f"\nDRAFT CLAIMS for {report.get('alert_id')}  (UNCHECKED - checks come in Step 6)")
    for section in report.get("sections", []):
        claims = section.get("claims", [])
        print(f"\n=== {section.get('section_id')} ({len(claims)} claims) " + "=" * 30)
        for c in claims:
            print(f"[{c.get('claim_id')}] ({c.get('type')}) "
                  + textwrap.fill(str(c.get("text")), width=90, subsequent_indent="    "))
            print(f"    value: {c.get('value')}")
            print(f"    sources: {', '.join(c.get('source_ids') or []) or '(none)'}")
            if c.get("scope"):
                print(f"    scope: {c.get('scope')}")

    s = report.get("suggestions") or {}
    print("\n=== SUGGESTIONS (the analyst decides) " + "=" * 30)
    print(f"Risk rating: {s.get('risk_rating')}")
    print(f"Action:      {s.get('recommended_action')}")
    print(f"Reason:      {s.get('reason')}")
    print(f"Based on:    {', '.join(s.get('based_on_claim_ids') or [])}")

    print(f"\nRun saved in: {result['run_dir']}")


if __name__ == "__main__":
    main()
