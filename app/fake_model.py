"""
fake_model.py - a PRETEND model, for tests and offline demos ONLY. It is NOT an AI model.

It builds a correct report straight from the case data with simple fixed rules,
so we can test and demonstrate the check loop without an API key, internet or cost.

    make_fake_model(case_data)      -> a function that behaves like generate_text(prompt)
    make_sequence_model([r1, r2])   -> returns r1 on the 1st call, r2 on the 2nd, ... (for tests)
    build_correct_report(case_data) -> the report dictionary itself
"""

import json
from collections import defaultdict

from collector import DATA_NOT_AVAILABLE


def make_fake_model(case_data):
    """Return a fake model function that always answers with a correct report for this case."""
    reply = json.dumps(build_correct_report(case_data), indent=2)

    def fake_model(prompt):
        fake_model.prompts.append(prompt)  # remember what was sent (tests look at this)
        return reply

    fake_model.prompts = []
    fake_model.model_name = "fake-model (offline demo, not AI)"
    return fake_model


def make_sequence_model(replies):
    """Return a fake model that gives replies[0], then replies[1], ... (the last one repeats)."""
    def sequence_model(prompt):
        sequence_model.prompts.append(prompt)
        index = min(len(sequence_model.prompts), len(replies)) - 1
        reply = replies[index]
        return reply if isinstance(reply, str) else json.dumps(reply)

    sequence_model.prompts = []
    sequence_model.model_name = "sequence-model (test)"
    return sequence_model


def build_correct_report(case):
    """Build a report that follows every rule, using only the case data."""
    claims_counter = iter(range(1, 10_000))

    def claim(text, kind, value, source_ids, scope=None):
        c = {"claim_id": f"C{next(claims_counter)}", "text": text, "type": kind,
             "value": value, "source_ids": list(source_ids)}
        if scope is not None:
            c["scope"] = scope
        return c

    alert, customer = case["alert"], case["customer"]
    flagged = case["transactions"]

    # 1. Case summary
    summary = [
        claim(f"The alert ID is {alert['alert_id']}.", "identity",
              {"field": "alert_id", "value": alert["alert_id"]}, [alert["alert_id"]]),
        claim(f"The customer's full name is {customer['full_name']}.", "identity",
              {"field": "full_name", "value": customer["full_name"]}, [customer["customer_id"]]),
        claim(f"The account number is {customer['account_number']}.", "identity",
              {"field": "account_number", "value": customer["account_number"]}, [customer["customer_id"]]),
        claim(f"The alert was raised on {_when(alert['raised_at'])}.", "time",
              alert["raised_at"], [alert["alert_id"]]),
        claim(f"The alert covers {len(flagged)} flagged transactions.", "count", len(flagged),
              [t["txn_id"] for t in flagged], {"table": "transactions", "flagged_by_alert": 1}),
    ]
    groups = defaultdict(list)
    for t in flagged:
        groups[(t["currency"], t["direction"])].append(t)
    for (currency, direction), txns in sorted(groups.items()):
        total = round(sum(t["amount"] for t in txns), 2)
        summary.append(claim(f"Total flagged {direction}s in {currency}: {total:,.2f} {currency}.", "amount",
                             {"amount": total, "currency": currency}, [t["txn_id"] for t in txns],
                             {"table": "transactions", "flagged_by_alert": 1,
                              "direction": direction, "currency": currency}))

    # 2. Customer profile and KYC
    profile = []
    for k in case["kyc_aml"]:
        for field, label in [("kyc_status", "KYC status"), ("kyc_last_updated", "KYC last update date"),
                             ("risk_category", "risk category")]:
            profile.append(claim(f"The {label} is {k[field]}.", "identity",
                                 {"field": field, "value": k[field]}, [k["kyc_id"]]))

    # 3. Timeline: flagged transactions and all log events, earliest first
    items = [(t["txn_time"], t["txn_id"], "txn", t) for t in flagged] + \
            [(g["event_time"], g["log_id"], "log", g) for g in case["devices_logs"]]
    timeline = []
    for when, rid, kind, r in sorted(items):
        if kind == "txn":
            verb, word = ("debited", "to") if r["direction"] == "debit" else ("credited", "from")
            timeline.append(claim(
                f"On {_when(when)}, {r['amount']:,.2f} {r['currency']} was {verb} via {r['channel']} "
                f"{word} {r['counterparty_name']}.", "amount",
                {"amount": r["amount"], "currency": r["currency"]}, [rid],
                {"table": "transactions", "flagged_by_alert": 1, "from": when, "to": when}))
        else:
            timeline.append(claim(
                f"On {_when(when)}: {r['event_type']} on device {r['device_id']} in {r['location_city']} "
                f"({r['outcome']}).", "event", {"event_type": r["event_type"], "time": when}, [rid]))

    # 4. Devices and the login linked to each flagged debit
    devices = []
    first_log_per_device = {}
    for g in case["devices_logs"]:
        first_log_per_device.setdefault(g["device_id"], g)
    for device_id, g in sorted(first_log_per_device.items()):
        devices.append(claim(f"Device {device_id} ({g['device_type']}) appears in the logs.", "identity",
                             {"field": "device_id", "value": device_id}, [g["log_id"]]))
    logs_by_id = {g["log_id"]: g for g in case["devices_logs"]}
    for t in flagged:
        if t["direction"] != "debit":
            continue
        if t["matching_log_id"] == DATA_NOT_AVAILABLE:
            devices.append(claim(f"For {t['txn_id']}, the matching login log is {DATA_NOT_AVAILABLE}.",
                                 "identity", {"field": "matching_log_id", "value": DATA_NOT_AVAILABLE},
                                 [t["txn_id"]]))
        else:
            g = logs_by_id[t["matching_log_id"]]
            devices.append(claim(f"{t['txn_id']} was made after {g['event_type']} {g['log_id']} on "
                                 f"{_when(g['event_time'])}.", "event",
                                 {"event_type": g["event_type"], "time": g["event_time"]},
                                 [t["txn_id"], g["log_id"]]))

    # 5. AML flags and earlier alerts
    aml = []
    for k in case["kyc_aml"]:
        aml.append(claim(f"The PEP flag is {k['pep_flag']}.", "identity",
                         {"field": "pep_flag", "value": k["pep_flag"]}, [k["kyc_id"]]))
        aml.append(claim(f"The sanctions hit flag is {k['sanctions_hit']}.", "identity",
                         {"field": "sanctions_hit", "value": k["sanctions_hit"]}, [k["kyc_id"]]))
    earlier = case["earlier_alerts"]
    aml.append(claim(f"Earlier alerts for this customer: {len(earlier)}.", "count", len(earlier),
                     [a["alert_id"] for a in earlier],
                     {"table": "alerts", "customer_id": customer["customer_id"], "before": alert["raised_at"]}))
    for a in earlier:
        aml.append(claim(f"Earlier alert {a['alert_id']} had the type {a['alert_type']}.", "identity",
                         {"field": "alert_type", "value": a["alert_type"]}, [a["alert_id"]]))

    # 6. Findings (facts only; the cause is for the analyst to decide)
    findings = []
    for direction in sorted({t["direction"] for t in flagged}):
        txns = [t for t in flagged if t["direction"] == direction]
        findings.append(claim(f"{len(txns)} flagged {direction} transactions are part of the alert.", "count",
                              len(txns), [t["txn_id"] for t in txns],
                              {"table": "transactions", "flagged_by_alert": 1, "direction": direction}))

    return {
        "alert_id": alert["alert_id"],
        "report_type": "full",
        "template_version": "v1",
        "sections": [
            {"section_id": "case_summary", "claims": summary},
            {"section_id": "customer_profile_kyc", "claims": profile},
            {"section_id": "transaction_timeline", "claims": timeline},
            {"section_id": "device_ip_location", "claims": devices},
            {"section_id": "aml_flags_earlier_alerts", "claims": aml},
            {"section_id": "findings_risk_rating", "claims": findings},
        ],
        "suggestions": {
            "risk_rating": "medium",
            "recommended_action": "Contact the customer to confirm the activity",
            "reason": "Offline demo suggestion based only on the flagged transactions.",
            "based_on_claim_ids": [c["claim_id"] for c in findings],
        },
    }


def _when(iso):
    """'2026-11-28T09:25:00' -> '2026-11-28 at 09:25'."""
    return f"{iso[:10]} at {iso[11:16]}" if "T" in iso else iso
