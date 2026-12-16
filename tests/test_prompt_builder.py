"""
test_prompt_builder.py - checks that the prompt holds the case data and the key rules.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

from collector import collect_case
from prompt_builder import build_prompt, load_template
from timeline import build_timeline


def make_prompt(alert_id, test_db):
    case = collect_case(alert_id, db_path=test_db)
    return build_prompt(case, build_timeline(case))


def test_prompt_contains_the_case_data(test_db):
    prompt = make_prompt("A-1001", test_db)
    for must_have in ["A-1001", "Asha Verma", "999900110001", "TXN-0105", "LOG-0104", "KYC-0001",
                      "2026-11-28T09:25:00"]:
        assert must_have in prompt, must_have


def test_prompt_contains_the_key_rules(test_db):
    prompt = make_prompt("A-1001", test_db)
    assert "Use ONLY the data provided" in prompt
    assert "data not available" in prompt
    assert "Do NOT state the cause of the fraud as a fact" in prompt
    assert "Return JSON ONLY" in prompt
    assert "source_ids" in prompt


def test_prompt_lists_every_template_section_and_action(test_db):
    prompt = make_prompt("A-1001", test_db)
    template = load_template()
    for section in template["sections"]:
        assert f'"{section["section_id"]}"' in prompt
    for action in template["recommended_actions"]:
        assert action in prompt


def test_all_slots_are_filled(test_db):
    prompt = make_prompt("A-1003", test_db)
    assert "{{" not in prompt and "}}" not in prompt


def test_prompt_shows_data_gaps_for_missing_data_case(test_db):
    prompt = make_prompt("A-1006", test_db)
    assert "TXN-0606" in prompt
    assert '"matching_log_id": "data not available"' in prompt


def test_prompt_never_contains_the_lookalike_customer(test_db):
    prompt = make_prompt("A-1008", test_db)
    assert "Rohan Mehra" in prompt
    assert "Rohan Mehta" not in prompt
    assert "TXN-0305" not in prompt
