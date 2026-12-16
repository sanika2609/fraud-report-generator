"""
report_checks.py - the tally checks for the report check loop (Loop A).

Plain Python only. NO model calls. Each check compares the model's claims with
the original data and returns a list of errors. Each error is a dictionary:
    {"check": "<check name>", "claim_id": "C7" or None, "message": "<exact, specific message>"}

Main function:
    run_all_checks(report, case_data, db_path=None)  ->  list of all errors ([] = all passed)

report:    the JSON the model returned (claim format: docs/02-design.md, section 2.6)
case_data: the dictionary from collector.collect_case()
db_path:   the database file. Needed to tell "does not exist at all" apart from
           "belongs to another customer", and to spot other customers' names.

This file is kept apart from the main code (in checks/) so the checks can be
reviewed and improved on their own.
"""

import json
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_ROOT / "data" / "fraud_poc.db"
TEMPLATE_FILE = PROJECT_ROOT / "report_template" / "full_report_v1.json"
KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge"   # guidelines (GL-..) and past reports (PR-..), Step 9
GUIDANCE_ID_RE = re.compile(r"^(?:GL|PR)-\d{2}$")

DATA_NOT_AVAILABLE = "data not available"   # must be the same text as in app/collector.py
CLAIM_TYPES = ("count", "amount", "event", "time", "identity")
TIMELINE_SECTION = "transaction_timeline"
EARLIER_ALERTS_SECTION = "aml_flags_earlier_alerts"
NO_CLAIM_SECTIONS = ("recommended_action", "evidence_references")  # suggestion block / built by code
ACCESS_EVENTS = ("login", "card_online_auth", "atm_card_used")     # same as collector's matching

# The names of all checks, in the order they run.
CHECK_NAMES = ["format", "source_exists", "numbers_match", "dates_times_match", "timeline_order",
               "same_case_only", "names_ids_match", "sections_complete", "data_not_available",
               "guidance_use", "past_report_copy"]   # the last two were added in Step 9

# Fields that hold a date or time, per kind of record.
TIME_FIELDS = ("txn_time", "event_time", "raised_at", "checked_at", "kyc_last_updated",
               "account_opened_on", "date_of_birth")

# Fields whose exact value must also appear in the claim text (names and IDs).
NAME_ID_FIELDS = ("full_name", "account_number", "customer_id", "alert_id", "kyc_id", "device_id",
                  "ip_address", "counterparty_name", "counterparty_account", "id_document_number")

# Which scope keys are allowed for which table.
SCOPE_KEYS = {
    "transactions": {"flagged_by_alert", "direction", "currency", "channel", "from", "to"},
    "devices_logs": {"event_type", "outcome", "from", "to"},
    "kyc_aml": set(),
    "alerts": {"customer_id", "before"},
}

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
                "eighteen", "nineteen", "twenty"]


# =====================================================================
# Run everything
# =====================================================================

def run_all_checks(report, case_data, db_path=None):
    """Run every check and return all errors together ([] means everything passed)."""
    errors = check_format(report, case_data, db_path)
    if not _top_level_ok(report):
        return errors  # the other checks cannot read a report with a broken shape
    for check in [check_source_exists, check_numbers_match, check_dates_times_match,
                  check_timeline_order, check_same_case_only, check_names_ids_match,
                  check_sections_complete, check_data_not_available,
                  check_guidance_use, check_past_report_copy]:
        errors.extend(check(report, case_data, db_path))
    return errors


def failed_check_names(errors):
    """The names of the checks that found at least one error, in CHECK_NAMES order."""
    failed = {e["check"] for e in errors}
    return [name for name in CHECK_NAMES if name in failed]


def format_errors(errors):
    """All errors as readable lines, e.g. for the fix prompt or printing."""
    return "\n".join(f"- [{e['check']}] {e['message']}" for e in errors)


# =====================================================================
# Check 0: format (the JSON has the right shape)
# =====================================================================

def check_format(report, case_data=None, db_path=None):
    errors = []
    if not isinstance(report, dict):
        return [_err("format", None, "The report must be a JSON object {...}.")]
    if not isinstance(report.get("sections"), list):
        return [_err("format", None, "The report has no 'sections' list.")]

    seen_ids = set()
    for i, section in enumerate(report["sections"], start=1):
        if not isinstance(section, dict) or not isinstance(section.get("section_id"), str):
            errors.append(_err("format", None, f"Section number {i} has no 'section_id'."))
            continue
        if not isinstance(section.get("claims"), list):
            errors.append(_err("format", None, f"Section '{section['section_id']}' has no 'claims' list."))
            continue
        for claim in section["claims"]:
            if not isinstance(claim, dict):
                errors.append(_err("format", None, f"Section '{section['section_id']}' has a claim that is not an object."))
                continue
            claim_id = claim.get("claim_id")
            for problem in _claim_problems(claim):
                errors.append(_err("format", claim_id, f"{claim_id or '(no claim_id)'}: {problem}"))
            if isinstance(claim_id, str):
                if claim_id in seen_ids:
                    errors.append(_err("format", claim_id, f"{claim_id}: claim_id is used more than once."))
                seen_ids.add(claim_id)
    return errors


def _claim_problems(claim):
    """List what is wrong with the shape of one claim ([] = shape is fine)."""
    problems = [f"missing field '{f}'." for f in ("claim_id", "text", "type", "value", "source_ids")
                if f not in claim]
    if problems:
        return problems
    if not isinstance(claim["claim_id"], str) or not claim["claim_id"]:
        problems.append("claim_id must be text like 'C1'.")
    if not isinstance(claim["text"], str) or not claim["text"].strip():
        problems.append("text must be a non-empty sentence.")
    if claim["type"] not in CLAIM_TYPES:
        problems.append(f"type '{claim['type']}' is not one of {', '.join(CLAIM_TYPES)}.")
        return problems
    ids = claim["source_ids"]
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        problems.append("source_ids must be a list of IDs.")

    value, kind = claim["value"], claim["type"]
    if kind == "count" and not (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
        problems.append("a count value must be a whole number (0 or more).")
    if kind == "amount" and not (isinstance(value, dict) and _is_number(value.get("amount"))
                                 and isinstance(value.get("currency"), str)):
        problems.append('an amount value must look like {"amount": 25000.00, "currency": "INR"}.')
    if kind == "event" and not (isinstance(value, dict) and isinstance(value.get("event_type"), str)
                                and isinstance(value.get("time"), str)):
        problems.append('an event value must look like {"event_type": "...", "time": "YYYY-MM-DDTHH:MM:SS"}.')
    if kind == "time" and not isinstance(value, str):
        problems.append('a time value must be text like "2026-11-28T15:02:00".')
    if kind == "identity" and not (isinstance(value, dict) and isinstance(value.get("field"), str)
                                   and "value" in value):
        problems.append('an identity value must look like {"field": "full_name", "value": "..."}.')

    if kind in ("count", "amount") and not (isinstance(claim.get("scope"), dict) and "table" in claim["scope"]):
        problems.append("count and amount claims need a 'scope' with a 'table'.")
    if isinstance(ids, list) and not ids and not (kind == "count" and value == 0):
        problems.append("source_ids is empty (only a count of 0 may have no sources).")
    if "guidance_ids" in claim and not (isinstance(claim["guidance_ids"], list)
                                        and all(isinstance(g, str) for g in claim["guidance_ids"])):
        problems.append("guidance_ids must be a list of document IDs like 'GL-02'.")
    return problems


# =====================================================================
# Check 1: source exists
# =====================================================================

def check_source_exists(report, case_data, db_path=None):
    errors = []
    known = _db_index(db_path)
    for _section, claim in _claims(report):
        for sid in claim["source_ids"]:
            if GUIDANCE_ID_RE.match(sid):
                continue  # a guidance document used as a source is reported by check_guidance_use
            if sid not in known:
                errors.append(_err("source_exists", claim["claim_id"],
                                   f"{claim['claim_id']}: source {sid} does not exist in the database."))
    return errors


# =====================================================================
# Check 2: numbers match (counts and totals recalculated)
# =====================================================================

def check_numbers_match(report, case_data, db_path=None):
    errors = []
    for _section, claim in _claims(report):
        if claim["type"] not in ("count", "amount"):
            continue
        cid, scope, value = claim["claim_id"], claim["scope"], claim["value"]

        # Is the scope valid?
        table = scope.get("table")
        if table not in SCOPE_KEYS:
            errors.append(_err("numbers_match", cid, f"{cid}: scope table '{table}' is not one of "
                                                     f"{', '.join(SCOPE_KEYS)}."))
            continue
        bad_keys = sorted(set(scope) - {"table"} - SCOPE_KEYS[table])
        if bad_keys:
            errors.append(_err("numbers_match", cid, f"{cid}: scope key(s) {', '.join(bad_keys)} cannot be "
                                                     f"used with table {table}."))
            continue
        if table == "alerts" and scope.get("customer_id", case_data["customer"]["customer_id"]) \
                != case_data["customer"]["customer_id"]:
            errors.append(_err("numbers_match", cid, f"{cid}: scope customer_id {scope['customer_id']} is not "
                                                     f"this case's customer {case_data['customer']['customer_id']}."))
            continue

        # Which records does the scope really cover? (re-calculated from the data)
        rows = _scope_rows(case_data, table, scope)
        actual_ids = [rid for rid, _ in rows]
        claimed = claim["source_ids"]
        missing = [i for i in actual_ids if i not in claimed]
        extra = [i for i in claimed if i not in actual_ids]
        if missing:
            errors.append(_err("numbers_match", cid, f"{cid}: source_ids leave out {', '.join(missing)}, which "
                                                     f"the scope {_short(scope)} includes."))
        if extra:
            errors.append(_err("numbers_match", cid, f"{cid}: source_ids include {', '.join(extra)}, which the "
                                                     f"scope {_short(scope)} does not cover."))

        if claim["type"] == "count":
            if value != len(actual_ids):
                errors.append(_err("numbers_match", cid, f"{cid}: Count wrong: report says {value}, actual "
                                                         f"{len(actual_ids)} ({_ids(actual_ids)})."))
            elif not _text_has_count(claim["text"], value):
                errors.append(_err("numbers_match", cid, f"{cid}: the text does not show the count {value}."))
            continue

        # Amount claims
        if table != "transactions":
            errors.append(_err("numbers_match", cid, f"{cid}: an amount claim must use scope table 'transactions'."))
            continue
        currencies = sorted({r["currency"] for _, r in rows})
        if len(currencies) > 1:
            errors.append(_err("numbers_match", cid, f"{cid}: the scope mixes currencies ({', '.join(currencies)}). "
                                                     f"Totals must be per currency; add \"currency\" to the scope."))
            continue
        if currencies and currencies[0] != value["currency"]:
            errors.append(_err("numbers_match", cid, f"{cid}: currency wrong: report says {value['currency']}, "
                                                     f"the records are in {currencies[0]}."))
            continue
        actual = round(sum(r["amount"] for _, r in rows), 2)
        if abs(actual - value["amount"]) > 0.005:
            errors.append(_err("numbers_match", cid, f"{cid}: Total wrong: report says {_money(value['amount'])} "
                                                     f"{value['currency']}, actual {_money(actual)} {value['currency']} "
                                                     f"(sources {_ids(actual_ids)})."))
        elif not _text_has_number(claim["text"], value["amount"]):
            errors.append(_err("numbers_match", cid, f"{cid}: the text does not show the amount "
                                                     f"{_money(value['amount'])}."))
    return errors


def _scope_rows(case_data, table, scope):
    """Return [(id, record), ...] that the scope covers, from THIS case's data only."""
    if table == "transactions":
        rows = [(t["txn_id"], t) for t in case_data["transactions"] + case_data["other_transactions"]]
        time_field = "txn_time"
    elif table == "devices_logs":
        rows = [(g["log_id"], g) for g in case_data["devices_logs"]]
        time_field = "event_time"
    elif table == "kyc_aml":
        return sorted((k["kyc_id"], k) for k in case_data["kyc_aml"])
    else:  # alerts = earlier alerts of this customer
        rows = [(a["alert_id"], a) for a in case_data["earlier_alerts"]]
        if "before" in scope:
            rows = [(i, a) for i, a in rows if a["raised_at"] < scope["before"]]
        return sorted(rows, key=lambda r: r[0])

    for key in ("flagged_by_alert", "direction", "currency", "channel", "event_type", "outcome"):
        if key in scope:
            rows = [(i, r) for i, r in rows if str(r.get(key)) == str(scope[key])]
    if "from" in scope:
        rows = [(i, r) for i, r in rows if r[time_field] >= scope["from"]]
    if "to" in scope:
        rows = [(i, r) for i, r in rows if r[time_field] <= scope["to"]]
    return sorted(rows, key=lambda r: r[0])


# =====================================================================
# Check 3: dates and times match
# =====================================================================

def check_dates_times_match(report, case_data, db_path=None):
    errors = []
    records = _case_records(case_data)
    for _section, claim in _claims(report):
        if claim["type"] not in ("event", "time"):
            continue
        cid = claim["claim_id"]
        claim_time = claim["value"]["time"] if claim["type"] == "event" else claim["value"]

        source_times = [(sid, f, records[sid][f]) for sid in claim["source_ids"] if sid in records
                        for f in TIME_FIELDS if f in records[sid] and records[sid][f] != DATA_NOT_AVAILABLE]
        if not any(sid in records for sid in claim["source_ids"]):
            continue  # unknown sources are reported by source_exists / same_case_only
        if claim_time not in [t for _, _, t in source_times]:
            shown = ", ".join(f"{sid} {f}={t}" for sid, f, t in source_times) or "no time in its sources"
            errors.append(_err("dates_times_match", cid, f"{cid}: time {claim_time} does not match its "
                                                         f"sources ({shown})."))
        elif not _text_shows_time(claim["text"], claim_time):
            errors.append(_err("dates_times_match", cid, f"{cid}: the text does not show the date and time "
                                                         f"{claim_time} (e.g. write '{_readable_time(claim_time)}')."))
    return errors


# =====================================================================
# Check 4: timeline order
# =====================================================================

def check_timeline_order(report, case_data, db_path=None):
    """Claims with a time in the timeline section must be earliest first.

    A claim "has a time" if it is an event or time claim, or an amount/count claim
    about exactly one record whose scope has from/to (a single transaction).
    Totals (several records) have no single time and are not ordered.
    """
    errors = []
    records = _case_records(case_data)
    latest = None  # (claim_id, time) of the latest time seen so far
    for section_id, claim in _claims(report):
        if section_id != TIMELINE_SECTION:
            continue
        t = _claim_time(claim, records)
        if t is None:
            continue
        if latest and t < latest[1]:
            errors.append(_err("timeline_order", claim["claim_id"],
                               f"Timeline order: {claim['claim_id']} ({t}) is listed after {latest[0]} "
                               f"({latest[1]}) but happened earlier. List events earliest first."))
        else:
            latest = (claim["claim_id"], t)
    return errors


def _claim_time(claim, records):
    if claim["type"] == "event":
        return claim["value"]["time"]
    if claim["type"] == "time":
        return claim["value"]
    if claim["type"] in ("amount", "count") and len(claim["source_ids"]) == 1 \
            and ("from" in claim["scope"] or "to" in claim["scope"]):
        record = records.get(claim["source_ids"][0], {})
        return record.get("txn_time") or record.get("event_time")
    return None


# =====================================================================
# Check 5: same case only
# =====================================================================

def check_same_case_only(report, case_data, db_path=None):
    errors = []
    records = _case_records(case_data, include_earlier=False)
    earlier = {a["alert_id"] for a in case_data["earlier_alerts"]}
    known = _db_index(db_path)
    alert_id = case_data["alert_id"]
    customer_id = case_data["customer"]["customer_id"]

    for section_id, claim in _claims(report):
        cid = claim["claim_id"]
        for sid in claim["source_ids"]:
            if sid in earlier:
                if section_id != EARLIER_ALERTS_SECTION:
                    errors.append(_err("same_case_only", cid, f"{cid}: earlier alert {sid} may only be cited in "
                                                              f"section '{EARLIER_ALERTS_SECTION}', not '{section_id}'."))
                continue
            if sid in records or sid not in known:
                continue  # belongs to this case, or does not exist (source_exists reports that)
            owner = known[sid]
            if owner["table"] == "customers":
                where = f"another customer ({sid})"
            else:
                where = f"alert {owner['alert_id']} (customer {owner['customer_id']})"
            errors.append(_err("same_case_only", cid, f"{cid}: source {sid} belongs to {where}, not to this case "
                                                      f"{alert_id} (customer {customer_id})."))
    return errors


# =====================================================================
# Check 6: names and IDs match (character by character)
# =====================================================================

def check_names_ids_match(report, case_data, db_path=None):
    errors = []
    records = _case_records(case_data)
    alert_id = case_data["alert_id"]
    customer = case_data["customer"]

    if report.get("alert_id") != alert_id:
        errors.append(_err("names_ids_match", None, f"The report's alert_id is '{report.get('alert_id')}', "
                                                    f"but this case is {alert_id}."))

    for _section, claim in _claims(report):
        cid, value = claim["claim_id"], claim["value"]
        sources = [(sid, records[sid]) for sid in claim["source_ids"] if sid in records]

        if claim["type"] == "identity" and sources:
            field = value["field"]
            with_field = [(sid, r[field]) for sid, r in sources if field in r]
            if not with_field:
                errors.append(_err("names_ids_match", cid, f"{cid}: none of its sources ({_ids(s for s, _ in sources)}) "
                                                           f"has a field called '{field}'."))
            elif not any(str(v) == str(value["value"]) for _, v in with_field):
                sid, v = with_field[0]
                errors.append(_err("names_ids_match", cid, f"{cid}: {field} mismatch: report says "
                                                           f"'{value['value']}', {sid} has '{v}' (must match exactly)."))
            elif field in NAME_ID_FIELDS and str(value["value"]) not in claim["text"]:
                errors.append(_err("names_ids_match", cid, f"{cid}: the text does not contain the exact {field} "
                                                           f"'{value['value']}'."))

        if claim["type"] == "event" and sources:
            types = [r.get("event_type") or r.get("direction") for _, r in sources]
            if value["event_type"] not in types:
                shown = ", ".join(f"{sid}: {t}" for (sid, _), t in zip(sources, types))
                errors.append(_err("names_ids_match", cid, f"{cid}: event type '{value['event_type']}' does not match "
                                                           f"its sources ({shown})."))

    # No claim may mention another customer's name or account number.
    texts = [(c["claim_id"], c["text"] + " " + json.dumps(c["value"])) for _, c in _claims(report)]
    suggestions = report.get("suggestions")
    if isinstance(suggestions, dict):
        texts.append(("suggestions", str(suggestions.get("reason", ""))))
    for other in _other_customers(db_path, customer["customer_id"]):
        for cid, text in texts:
            if other["full_name"].lower() in text.lower():
                errors.append(_err("names_ids_match", cid, f"{cid}: mentions '{other['full_name']}', a different "
                                                           f"customer ({other['customer_id']}). This case's customer "
                                                           f"is '{customer['full_name']}'."))
            if other["account_number"] in text:
                errors.append(_err("names_ids_match", cid, f"{cid}: mentions account {other['account_number']}, which "
                                                           f"belongs to {other['customer_id']}. This case's account is "
                                                           f"{customer['account_number']}."))
    return errors


# =====================================================================
# Check 7: sections complete (and the suggestions block is valid)
# =====================================================================

def check_sections_complete(report, case_data, db_path=None):
    errors = []
    template = json.loads(TEMPLATE_FILE.read_text(encoding="utf-8"))
    all_ids = [s["section_id"] for s in template["sections"]]
    required = [s for s in all_ids if s not in NO_CLAIM_SECTIONS]

    found = []
    for section in report["sections"]:
        if not isinstance(section, dict) or not isinstance(section.get("section_id"), str):
            continue
        sid = section["section_id"]
        if sid not in all_ids:
            errors.append(_err("sections_complete", None, f"Unknown section '{sid}'. Use only: {', '.join(required)}."))
        elif sid in found:
            errors.append(_err("sections_complete", None, f"Section '{sid}' appears more than once."))
        elif sid in NO_CLAIM_SECTIONS and section.get("claims"):
            errors.append(_err("sections_complete", None, f"Section '{sid}' must not contain claims "
                                                          f"(use the 'suggestions' block / it is built by code)."))
        found.append(sid)

    claims_by_section = {s["section_id"]: s.get("claims") for s in report["sections"]
                         if isinstance(s, dict) and isinstance(s.get("section_id"), str)}
    for sid in required:
        if sid not in claims_by_section:
            errors.append(_err("sections_complete", None, f"Section '{sid}' is missing."))
        elif not claims_by_section[sid]:
            errors.append(_err("sections_complete", None, f"Section '{sid}' is empty (it needs at least one claim)."))

    order = [s for s in found if s in required]
    if order != [s for s in required if s in order]:
        errors.append(_err("sections_complete", None, f"Sections are not in template order. Expected order: "
                                                      f"{', '.join(required)}."))

    # The suggestions block (risk rating and action are only suggestions; the analyst decides).
    s = report.get("suggestions")
    if not isinstance(s, dict):
        errors.append(_err("sections_complete", None, "The 'suggestions' block is missing."))
        return errors
    if s.get("risk_rating") not in template["risk_ratings"]:
        errors.append(_err("sections_complete", None, f"suggestions.risk_rating '{s.get('risk_rating')}' must be "
                                                      f"one of: {', '.join(template['risk_ratings'])}."))
    if s.get("recommended_action") not in template["recommended_actions"]:
        errors.append(_err("sections_complete", None, f"suggestions.recommended_action '{s.get('recommended_action')}' "
                                                      f"is not one of the fixed actions (copy one exactly)."))
    if not isinstance(s.get("reason"), str) or not s["reason"].strip():
        errors.append(_err("sections_complete", None, "suggestions.reason is empty."))
    claim_ids = {c["claim_id"] for _, c in _claims(report)}
    based_on = s.get("based_on_claim_ids")
    if not isinstance(based_on, list) or not based_on:
        errors.append(_err("sections_complete", None, "suggestions.based_on_claim_ids must list at least one claim_id."))
    else:
        unknown = [c for c in based_on if c not in claim_ids]
        if unknown:
            errors.append(_err("sections_complete", None, f"suggestions.based_on_claim_ids refers to claims that do "
                                                          f"not exist: {', '.join(map(str, unknown))}."))
    return errors


# =====================================================================
# Check 8: "data not available" only where data is really missing
# =====================================================================

def check_data_not_available(report, case_data, db_path=None):
    errors = []
    records = _case_records(case_data)
    gap_pairs = {(g["source_id"], g["field"]) for g in case_data["data_gaps"]}
    gap_sources = {g["source_id"] for g in case_data["data_gaps"]}

    for _section, claim in _claims(report):
        cid, value, ids = claim["claim_id"], claim["value"], claim["source_ids"]

        # 1. "data not available" is allowed only where the collector found a gap.
        if _mentions_dna(claim):
            if claim["type"] == "identity":
                field = value["field"]
                if not any((sid, field) in gap_pairs for sid in ids):
                    actual = next((f"{sid} has '{records[sid][field]}'" for sid in ids
                                   if sid in records and field in records[sid]), "the data has a value")
                    errors.append(_err("data_not_available", cid, f"{cid}: says {field} is '{DATA_NOT_AVAILABLE}', "
                                                                  f"but {actual}."))
            elif not any(sid in gap_sources for sid in ids):
                errors.append(_err("data_not_available", cid, f"{cid}: says '{DATA_NOT_AVAILABLE}', but its sources "
                                                              f"({_ids(ids)}) have no missing data."))

        # 2. A transaction may only be linked to the login/access log the collector matched.
        debits = [records[s] for s in ids if s in records and "matching_log_id" in records[s]
                  and records[s].get("direction") == "debit"]
        logs = [records[s] for s in ids if s in records and records[s].get("event_type") in ACCESS_EVENTS]
        if debits and logs:
            for txn in debits:
                if txn["matching_log_id"] == DATA_NOT_AVAILABLE:
                    for log in logs:
                        errors.append(_err("data_not_available", cid,
                                           f"{cid}: links {txn['txn_id']} to {log['log_id']}, but no matching login/"
                                           f"access log was found for {txn['txn_id']} ({DATA_NOT_AVAILABLE}). "
                                           f"Do not link them."))
            matched = {t["matching_log_id"] for t in debits}
            for log in logs:
                if log["log_id"] not in matched and not any(t["matching_log_id"] == DATA_NOT_AVAILABLE for t in debits):
                    errors.append(_err("data_not_available", cid,
                                       f"{cid}: links {_ids(t['txn_id'] for t in debits)} to {log['log_id']}, but "
                                       f"the matching log is {_ids(sorted(matched))}."))
    return errors


def _mentions_dna(claim):
    return DATA_NOT_AVAILABLE in claim["text"].lower() or DATA_NOT_AVAILABLE in json.dumps(claim["value"]).lower()


# =====================================================================
# Check 9: guidance is never the source of a case fact  (Step 9)
# =====================================================================

def check_guidance_use(report, case_data, db_path=None, knowledge_dir=None):
    """Guidelines (GL-..) and past reports (PR-..) may be listed in guidance_ids, never in source_ids."""
    errors = []
    known_docs = {d["doc_id"] for d in load_knowledge(knowledge_dir)}
    for _section, claim in _claims(report):
        cid = claim["claim_id"]
        guidance_sources = [s for s in claim["source_ids"] if GUIDANCE_ID_RE.match(s) or s in known_docs]
        case_sources = [s for s in claim["source_ids"] if s not in guidance_sources]
        for doc_id in guidance_sources:
            only = " as its ONLY source" if not case_sources else ""
            errors.append(_err("guidance_use", cid, f"{cid}: cites guidance document {doc_id}{only} for a case fact. "
                                                    f"Case facts must cite case records; put guidance in guidance_ids."))
        for doc_id in claim.get("guidance_ids", []):
            if doc_id not in known_docs:
                errors.append(_err("guidance_use", cid, f"{cid}: guidance_ids lists {doc_id}, which is not a known "
                                                        f"guidance document."))
    return errors


# =====================================================================
# Check 10: nothing copied from a past report  (Step 9)
# =====================================================================

def check_past_report_copy(report, case_data, db_path=None, knowledge_dir=None):
    """No name or figure that appears ONLY in a past report may appear in the new report.

    Figures: numbers of 100 or more, or with decimals (small counts like '3' are too common to judge).
    A figure or name that is also in this case's own data is allowed.
    """
    errors = []
    past = [d for d in load_knowledge(knowledge_dir) if d["doc_type"] == "past_report"]
    if not past:
        return errors
    case_numbers = known_case_numbers(case_data)
    case_text = json.dumps(case_data, ensure_ascii=False).lower()

    past_figures = {}   # figure -> doc_id
    past_names = {}     # name   -> doc_id
    for doc in past:
        for number in _numbers_in(strip_non_figures(doc["text"])):
            if (number >= 100 or number != int(number)) and not _in_numbers(number, case_numbers):
                past_figures.setdefault(number, doc["doc_id"])
        for name in doc["names"]:
            if name.lower() not in case_text:
                past_names.setdefault(name, doc["doc_id"])

    for _section, claim in _claims(report):
        cid = claim["claim_id"]
        text = claim["text"] + " " + json.dumps(claim["value"], ensure_ascii=False)
        for number in _numbers_in(strip_non_figures(text)):
            for figure, doc_id in past_figures.items():
                if abs(number - figure) < 0.005:
                    errors.append(_err("past_report_copy", cid, f"{cid}: the figure {_money(figure)} appears only in "
                                                                f"past report {doc_id}, not in this case's data. "
                                                                f"Never copy figures from past reports."))
        for name, doc_id in past_names.items():
            if name.lower() in text.lower():
                errors.append(_err("past_report_copy", cid, f"{cid}: the name '{name}' appears only in past report "
                                                            f"{doc_id}, not in this case's data. Never copy names "
                                                            f"from past reports."))
    return errors


def load_knowledge(knowledge_dir=None):
    """Read the knowledge documents: [{"doc_id", "doc_type", "title", "names", "text"}, ...].

    Each file starts with a small header (ID:, Type:, Title:, Names:) and a line '---'.
    """
    docs = []
    for path in sorted(Path(knowledge_dir or KNOWLEDGE_DIR).glob("*.md")):
        head, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
        fields = dict(line.split(":", 1) for line in head.splitlines() if ":" in line)
        fields = {k.strip().lower(): v.strip() for k, v in fields.items()}
        docs.append({"doc_id": fields.get("id", path.stem), "doc_type": fields.get("type", ""),
                     "title": fields.get("title", ""), "text": body.strip(),
                     "names": [n.strip() for n in fields.get("names", "").split(",") if n.strip()]})
    return docs


# Patterns for text that LOOKS like a number but is not a figure: IDs, dates and clock times.
ID_RE = re.compile(r"\b[A-Z]{1,4}-\d{2,4}\b")
ISO_DATETIME_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?)?\b")
CLOCK_RE = re.compile(r"(?<![\d:])(\d{1,2})[:.](\d{2})(?::\d{2})?(?![\d])")
_MONTH_WORDS = "|".join(m[:3] for m in MONTHS)
DAY_MONTH_RE = re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH_WORDS})[a-z]*\.?(?:\s+\d{{4}})?",
                          re.IGNORECASE)
MONTH_DAY_RE = re.compile(rf"\b(?:{_MONTH_WORDS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?",
                          re.IGNORECASE)


def strip_non_figures(text):
    """Remove IDs, dates and clock times, so only real figures (amounts, counts, accounts) remain."""
    text = ISO_DATETIME_RE.sub(" ", ID_RE.sub(" ", text))
    return CLOCK_RE.sub(" ", DAY_MONTH_RE.sub(" ", MONTH_DAY_RE.sub(" ", text)))


def known_case_numbers(case):
    """Every figure a statement about this case could correctly use (amounts, totals, counts, accounts ...)."""
    txns = case["transactions"] + case["other_transactions"]
    numbers = set()
    for t in txns:
        numbers.add(t["amount"])
        if isinstance(t.get("balance_after"), (int, float)):
            numbers.add(t["balance_after"])
    for group in (case["transactions"], txns):  # totals of flagged, and of all, per currency + direction
        totals, counts = defaultdict(float), defaultdict(int)
        for t in group:
            totals[(t["currency"], t["direction"])] += t["amount"]
            counts[t["direction"]] += 1
        numbers.update(round(v, 2) for v in totals.values())
        numbers.update(counts.values())
        numbers.add(len(group))
    devices = {g["device_id"] for g in case["devices_logs"]}
    numbers.update({len(case["devices_logs"]), len(devices), len(case["earlier_alerts"]), 0, 1})
    if isinstance(case["alert"].get("risk_score"), int):
        numbers.add(case["alert"]["risk_score"])
    for account in [case["customer"]["account_number"]] + [t.get("counterparty_account") for t in txns]:
        if account and str(account).isdigit():
            numbers.add(float(account))
    # Figures written inside the records' own notes, e.g. "IMPS daily limit raised from 25,000 to 1,00,000".
    notes = [g.get("details") for g in case["devices_logs"]] + [t.get("description") for t in txns] \
        + [k.get("aml_notes") for k in case["kyc_aml"]] + [case["alert"].get("alert_reason")]
    for note in notes:
        if isinstance(note, str):
            numbers.update(_numbers_in(note))
    return numbers


def _in_numbers(number, numbers):
    return any(abs(number - n) < 0.005 for n in numbers)


# =====================================================================
# Shared helpers
# =====================================================================

def _err(check, claim_id, message):
    return {"check": check, "claim_id": claim_id, "message": message}


def _top_level_ok(report):
    return isinstance(report, dict) and isinstance(report.get("sections"), list)


def _claims(report):
    """Yield (section_id, claim) for every claim with a correct shape (others are reported by check_format)."""
    for section in report.get("sections", []):
        if not isinstance(section, dict) or not isinstance(section.get("claims"), list):
            continue
        for claim in section["claims"]:
            if isinstance(claim, dict) and not _claim_problems(claim):
                yield section.get("section_id"), claim


def _case_records(case_data, include_earlier=True):
    """Every record of this case, by its ID: alert, customer, KYC, transactions, logs (+ earlier alerts)."""
    records = {case_data["alert_id"]: case_data["alert"]}
    if case_data.get("customer"):
        records[case_data["customer"]["customer_id"]] = case_data["customer"]
    for k in case_data["kyc_aml"]:
        records[k["kyc_id"]] = k
    for t in case_data["transactions"] + case_data["other_transactions"]:
        records[t["txn_id"]] = t
    for g in case_data["devices_logs"]:
        records[g["log_id"]] = g
    if include_earlier:
        for a in case_data["earlier_alerts"]:
            records[a["alert_id"]] = a
    return records


def _db_index(db_path):
    """Every ID in the whole database -> which table, alert and customer it belongs to."""
    conn = sqlite3.connect(db_path or DEFAULT_DB)
    index = {}
    queries = [
        ("customers", "SELECT customer_id, NULL, customer_id FROM customers"),
        ("alerts", "SELECT alert_id, alert_id, customer_id FROM alerts"),
        ("kyc_aml", "SELECT kyc_id, alert_id, customer_id FROM kyc_aml"),
        ("transactions", "SELECT txn_id, alert_id, customer_id FROM transactions"),
        ("devices_logs", "SELECT log_id, alert_id, customer_id FROM devices_logs"),
    ]
    for table, sql in queries:
        for rid, alert_id, customer_id in conn.execute(sql):
            index[rid] = {"table": table, "alert_id": alert_id, "customer_id": customer_id}
    conn.close()
    return index


def _other_customers(db_path, customer_id):
    conn = sqlite3.connect(db_path or DEFAULT_DB)
    rows = conn.execute("SELECT customer_id, full_name, account_number FROM customers WHERE customer_id != ?",
                        (customer_id,)).fetchall()
    conn.close()
    return [{"customer_id": r[0], "full_name": r[1], "account_number": r[2]} for r in rows]


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _money(amount):
    return f"{amount:,.2f}"


def _ids(ids):
    ids = list(ids)
    return ", ".join(ids) if ids else "none"


def _short(scope):
    return json.dumps(scope, separators=(", ", ": "))


def _numbers_in(text):
    """All numbers written in a text, e.g. '25,000.00 INR' -> [25000.0]. Commas are ignored."""
    numbers = []
    for match in re.finditer(r"\d[\d,]*(?:\.\d+)?", text):
        try:
            numbers.append(float(match.group().rstrip(",").replace(",", "")))
        except ValueError:
            pass
    return numbers


def _text_has_number(text, number):
    return any(abs(n - number) < 0.005 for n in _numbers_in(text))


def _text_has_count(text, n):
    if _text_has_number(text, n):
        return True
    return n < len(NUMBER_WORDS) and re.search(rf"\b{NUMBER_WORDS[n]}\b", text, re.IGNORECASE) is not None


def _text_shows_time(text, iso):
    """True if the text shows the same date (and clock time, if there is one) as the ISO value."""
    if not _text_has_date(text, iso[:10]):
        return False
    if "T" in iso:
        hh, mm = iso[11:13], iso[14:16]
        return _text_has_clock(text, hh, mm)
    return True


def _text_has_date(text, date):
    try:
        year, month, day = date.split("-")
        month_name = MONTHS[int(month) - 1]
    except (ValueError, IndexError):
        return date in text
    d, m = int(day), int(month)
    names = f"(?:{month_name}|{month_name[:3]})"
    patterns = [
        re.escape(date),                                                   # 2026-11-28
        rf"(?<!\d)0?{d}(?:st|nd|rd|th)?\s+(?:of\s+)?{names}\b",            # 28 Nov / 28th November
        rf"\b{names}\.?\s+0?{d}(?:st|nd|rd|th)?(?!\d)",                    # Nov 28 / November 28th
        rf"(?<!\d)0?{d}[/.-]0?{m}[/.-]{year}(?!\d)",                       # 28/11/2026, 28-11-2026
    ]
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _text_has_clock(text, hh, mm):
    h = int(hh)
    h12, ampm = (h % 12 or 12), ("a" if h < 12 else "p")
    patterns = [
        rf"(?<!\d){hh}:{mm}(?!\d)",                       # 09:25
        rf"(?<!\d){h}:{mm}(?!\d)",                        # 9:25
        rf"(?<!\d)0?{h12}[:.]{mm}\s*{ampm}\.?\s?m\b\.?",  # 9:25 AM / 1.05 p.m.
    ]
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _readable_time(iso):
    if "T" not in iso:
        return iso
    return f"{iso[:10]} at {iso[11:16]}"
