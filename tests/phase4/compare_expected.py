"""
compare_expected.py - compares a FINAL report (the model's claims) with data/expected/<case>.json.

This is an INDEPENDENT second check: it does not use the app's tally checks, only the answer key.

    compare(report, alert_id) -> {"matched": True/False, "fields": {field: "ok" | "WRONG: ..." | "not stated"}, ...}

A run "matches" only if every REQUIRED field is "ok":
  flagged_count, totals, customer_name, account_number, device_ids, first_suspicious_time,
  last_suspicious_time, no_forbidden_ids, (A-1006 only) gaps_respected
first_event_time / last_event_time are recorded as "stated"/"not stated" only (the template does not require them).
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "checks")]
from report_checks import _text_shows_time  # noqa: E402

DNA = "data not available"
REQUIRED = ["flagged_count", "totals", "customer_name", "account_number", "device_ids",
            "first_suspicious_time", "last_suspicious_time", "no_forbidden_ids"]


def _claims(report):
    for section in (report or {}).get("sections", []) or []:
        for claim in section.get("claims", []) or []:
            if isinstance(claim, dict):
                yield claim


def _mentions_time(claims, iso):
    for c in claims:
        blob = json.dumps(c, ensure_ascii=False)
        if iso in blob or _text_shows_time(str(c.get("text", "")), iso):
            return True
    return False


def compare(report, alert_id):
    expected = json.loads((ROOT / "data" / "expected" / f"{alert_id}.json").read_text(encoding="utf-8"))
    claims = list(_claims(report))
    everything = json.dumps(report or {}, ensure_ascii=False)
    fields = {}

    if report is None:
        return {"matched": False, "fields": {f: "no final report" for f in REQUIRED}, "info": {}}

    # 1. Flagged count: a count claim over flagged transactions (all directions), or per-direction counts adding up.
    # Phase 4 fix F-7: a count claim whose sources are EXACTLY all flagged transactions counts too, whatever
    # extra scope labels it has (e.g. direction/currency when every flagged transaction is an INR debit).
    flagged_ids = set(expected["suspicious_txn_ids"])
    flagged_counts = [c for c in claims if c.get("type") == "count" and isinstance(c.get("scope"), dict)
                      and c["scope"].get("table") == "transactions" and str(c["scope"].get("flagged_by_alert")) == "1"
                      and (set(c.get("source_ids") or []) == flagged_ids
                           or not any(k in c["scope"] for k in ("direction", "currency", "channel", "from", "to")))]
    if flagged_counts:
        values = {c["value"] for c in flagged_counts}
        fields["flagged_count"] = "ok" if values == {expected["suspicious_txn_count"]} else \
            f"WRONG: report {sorted(values)}, expected {expected['suspicious_txn_count']}"
    else:
        per_dir = {c["scope"].get("direction"): c["value"] for c in claims if c.get("type") == "count"
                   and isinstance(c.get("scope"), dict) and str(c["scope"].get("flagged_by_alert")) == "1"
                   and c["scope"].get("direction") and len(c["scope"]) == 3}
        if per_dir:
            total = sum(v for v in per_dir.values() if isinstance(v, int))
            fields["flagged_count"] = "ok" if total == expected["suspicious_txn_count"] else \
                f"WRONG: per-direction counts {per_dir} add to {total}, expected {expected['suspicious_txn_count']}"
        else:
            fields["flagged_count"] = "not stated"

    # 2. Totals: for each expected (currency, direction), an amount claim whose sources are exactly that group.
    from collector import collect_case  # case data only to know which transactions form each group
    case = collect_case(alert_id)
    totals_result = []
    for t in expected["suspicious_totals"]:
        group = {x["txn_id"] for x in case["transactions"] if x["currency"] == t["currency"]
                 and x["direction"] == t["direction"]}
        matches = [c for c in claims if c.get("type") == "amount" and isinstance(c.get("value"), dict)
                   and set(c.get("source_ids") or []) == group and c["value"].get("currency") == t["currency"]]
        if not matches:
            totals_result.append(f"{t['currency']} {t['direction']}: not stated")
        elif all(abs(float(c["value"].get("amount", -1)) - t["amount"]) < 0.005 for c in matches):
            totals_result.append(f"{t['currency']} {t['direction']}: ok")
        else:
            totals_result.append(f"{t['currency']} {t['direction']}: WRONG {[c['value'].get('amount') for c in matches]} "
                                 f"expected {t['amount']}")
    fields["totals"] = "ok" if all(r.endswith(": ok") for r in totals_result) else \
        ("WRONG: " if any("WRONG" in r for r in totals_result) else "not stated: ") + "; ".join(totals_result)

    # 3-4. Name and account exactly.
    fields["customer_name"] = "ok" if expected["customer_name"] in everything else "not stated"
    fields["account_number"] = "ok" if expected["account_number"] in everything else "not stated"

    # 5. Every expected device ID mentioned.
    missing_devices = [d for d in expected["device_ids"] if d not in everything]
    fields["device_ids"] = "ok" if not missing_devices else f"not stated: {missing_devices}"

    # 6-7. First and last suspicious transaction times appear.
    fields["first_suspicious_time"] = "ok" if _mentions_time(claims, expected["first_suspicious_txn_time"]) else "not stated"
    fields["last_suspicious_time"] = "ok" if _mentions_time(claims, expected["last_suspicious_txn_time"]) else "not stated"

    # 8. No forbidden IDs, and no other customer's name or account (look-alike cases).
    other = {"A-1003": ["Rohan Mehra", "999900314526"], "A-1008": ["Rohan Mehta", "999900314520"]}.get(alert_id, [])
    found = [f for f in expected.get("forbidden_ids", []) + other if f in everything]
    fields["no_forbidden_ids"] = "ok" if not found else f"WRONG: found {found}"

    # 9. A-1006: gaps respected - TXN-0606 never linked to a log; KYC date never invented.
    if alert_id == "A-1006":
        problems = []
        for c in claims:
            ids = c.get("source_ids") or []
            if "TXN-0606" in ids and any(i.startswith("LOG-") for i in ids):
                problems.append(f"{c.get('claim_id')} links TXN-0606 to {[i for i in ids if i.startswith('LOG-')]}")
            v = c.get("value")
            if isinstance(v, dict) and v.get("field") == "kyc_last_updated" and v.get("value") != DNA:
                problems.append(f"{c.get('claim_id')} states a KYC date '{v.get('value')}'")
        fields["gaps_respected"] = "ok" if not problems else f"WRONG: {problems}"

    info = {"first_event_time": "stated" if _mentions_time(claims, expected["first_event_time"]) else "not stated",
            "last_event_time": "stated" if _mentions_time(claims, expected["last_event_time"]) else "not stated",
            "claims": len(claims)}
    required = REQUIRED + (["gaps_respected"] if alert_id == "A-1006" else [])
    return {"matched": all(fields[f] == "ok" for f in required), "fields": fields, "info": info}
