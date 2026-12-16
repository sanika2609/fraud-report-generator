"""
timeline.py - turns collected case data into one list of events in time order.

Main function:  build_timeline(case_data)  ->  list of timeline entries.

case_data is the dictionary returned by collector.collect_case().
The timeline includes ALL transactions (flagged and normal) and ALL device /
IP / location / audit log events of the case. Earlier alerts are not included
because they belong to other cases.
"""


def build_timeline(case_data):
    """Return a list of entries, sorted by time.

    Each entry: {"time", "event_type", "description", "amount", "currency",
                 "source_id", "flagged"}
    Events at the same time are sorted by source_id, so the result is
    always exactly the same for the same data.
    """
    entries = []

    for txn in case_data["transactions"] + case_data["other_transactions"]:
        entries.append(_from_transaction(txn))

    for log in case_data["devices_logs"]:
        entries.append(_from_log(log))

    # Sort by time first, then by ID to break ties the same way every time.
    entries.sort(key=lambda entry: (entry["time"], entry["source_id"]))
    return entries


def _from_transaction(txn):
    word = "to" if txn["direction"] == "debit" else "from"
    return {
        "time": txn["txn_time"],
        "event_type": txn["direction"],            # "debit" or "credit"
        "description": f"{txn['channel']} {word} {txn['counterparty_name']}",
        "amount": txn["amount"],
        "currency": txn["currency"],
        "source_id": txn["txn_id"],
        "flagged": txn["flagged_by_alert"] == 1,  # True = included in the alert
    }


def _from_log(log):
    return {
        "time": log["event_time"],
        "event_type": log["event_type"],           # login, password_change, ...
        "description": (f"{log['details']} [{log['device_id']}, {log['location_city']}, "
                        f"{log['outcome']}]"),
        "amount": None,                            # log events have no amount
        "currency": None,
        "source_id": log["log_id"],
        "flagged": None,                           # only transactions can be flagged
    }
