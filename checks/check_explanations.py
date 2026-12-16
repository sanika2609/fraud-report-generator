"""
check_explanations.py - plain-English words for each check name (Step 8C).

The checks in report_checks.py report errors with a short code name, e.g. "sections_complete".
An analyst should not have to know those names, so the web pages show the words below instead
(the code name is still shown next to them, for whoever maintains the checks).

Kept in checks/ (next to the checks themselves) so the wording can be improved on its own.
"""

# check name -> (short label for one-line lists, one plain sentence for the review page)
CHECK_EXPLANATIONS = {
    "format": ("wrong format",
               "The AI's answer was not in the required shape (statements with source IDs)."),
    "source_exists": ("unknown source ID",
                      "A statement points to a record ID that does not exist for this case."),
    "numbers_match": ("numbers don't match",
                      "An amount, total or count is different from the real data."),
    "dates_times_match": ("wrong date or time",
                          "A date or time is different from the real record."),
    "timeline_order": ("timeline out of order",
                       "Events in the timeline are not listed earliest first."),
    "same_case_only": ("data from another case",
                       "A statement uses data that belongs to a different alert or customer."),
    "names_ids_match": ("name or ID mismatch",
                        "A name, account number or ID is not written exactly as in the data."),
    "sections_complete": ("section empty",
                          "A required section of the report is empty, often because this case "
                          "has no data for it."),
    "data_not_available": ("'data not available' used wrongly",
                           "The report says data is not available, but the data is there."),
    "guidance_use": ("guidance used as evidence",
                     "A guideline or past report was cited as if it were evidence for this case."),
    "past_report_copy": ("copied from a past report",
                         "A name or figure was copied from a past report instead of this case's data."),
    "model": ("AI problem",
              "The AI model could not be reached, or gave no answer that could be read."),
}


def short_label(check):
    """Short words for a check name, e.g. 'section empty'. Unknown names are shown as they are."""
    return CHECK_EXPLANATIONS.get(check, (check, ""))[0]


def explain(check):
    """One plain sentence for a check name ('' if the name is unknown)."""
    return CHECK_EXPLANATIONS.get(check, (check, ""))[1]
