"""
edit_checks.py - "Re-run checks on my edits".

An analyst's edit is free text, not structured claims, so the full tally checks
cannot run on it. Instead this text check finds every figure, date, time, ID and
name in the edited text and confirms each one exists in THIS case's data.
Anything it cannot match is listed as a problem. Plain Python, no model.

    check_edited_text(text, case_data, db_path=None) -> {"problems": [...], "verified": [...], "checked_at": ...}
"""

import re
from datetime import datetime

# Shared helpers live in report_checks.py (since Step 9), so both files find dates and figures the same way.
from report_checks import (CLOCK_RE, DAY_MONTH_RE, ISO_DATETIME_RE, MONTH_DAY_RE, TIME_FIELDS, _case_records,
                           _db_index, _money, _numbers_in, _other_customers, known_case_numbers)

ID_RE = re.compile(r"\b[A-Z]{1,4}-\d{3,4}\b")   # case record IDs (TXN-0105, LOG-0104, A-1001 ...)


def check_edited_text(text, case_data, db_path=None):
    problems, verified = [], []
    records = _case_records(case_data)
    known = _db_index(db_path)

    # 1. IDs must belong to this case.
    for sid in dict.fromkeys(ID_RE.findall(text)):
        if sid in records:
            verified.append(f"ID {sid} belongs to this case.")
        elif sid in known:
            owner = known[sid]
            problems.append(f"ID {sid} belongs to another case (alert {owner['alert_id']}, "
                            f"customer {owner['customer_id']}).")
        else:
            problems.append(f"ID {sid} does not exist.")

    # 2. Dates and clock times must appear in this case's records.
    times = {str(r[f]) for r in records.values() for f in TIME_FIELDS if r.get(f)}
    dates = {t[:10] for t in times}
    clocks = {t[11:16] for t in times if "T" in t}
    for value in dict.fromkeys(ISO_DATETIME_RE.findall(text)):
        ok = value[:10] in dates and (len(value) == 10 or value[11:16] in clocks)
        (verified if ok else problems).append(
            f"Date/time {value} {'matches' if ok else 'does not match'} a record of this case.")
    clean = ISO_DATETIME_RE.sub(" ", ID_RE.sub(" ", text))
    for h, m in dict.fromkeys(CLOCK_RE.findall(clean)):
        clock = f"{int(h):02d}:{m}"
        ok = clock in clocks
        (verified if ok else problems).append(
            f"Time {clock} {'matches' if ok else 'does not match'} a record time of this case.")

    # 3. Figures (amounts, totals, counts) must match this case's numbers.
    clean = CLOCK_RE.sub(" ", DAY_MONTH_RE.sub(" ", MONTH_DAY_RE.sub(" ", clean)))
    known_numbers = known_case_numbers(case_data)
    for number in dict.fromkeys(_numbers_in(clean)):
        if 1900 <= number <= 2100 and number == int(number):
            continue  # a year
        ok = any(abs(number - k) < 0.005 for k in known_numbers)
        (verified if ok else problems).append(
            f"Figure {_money(number)} {'matches' if ok else 'does not match any amount, total or count in'} "
            f"{'this case.' if ok else 'this case.'}")

    # 4. No other customer's name or account number.
    for other in _other_customers(db_path, case_data["customer"]["customer_id"]):
        if other["full_name"].lower() in text.lower():
            problems.append(f"Mentions '{other['full_name']}', a different customer ({other['customer_id']}).")
        if other["account_number"] in text:
            problems.append(f"Mentions account {other['account_number']}, which belongs to {other['customer_id']}.")

    return {"problems": problems, "verified": verified,
            "checked_at": datetime.now().isoformat(timespec="seconds")}


