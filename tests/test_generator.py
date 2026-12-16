"""
test_generator.py - tests for app/generator.py using a FAKE model.

No real model is called, so these tests are free, fast and always give the same result.
Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import json
from pathlib import Path

from generator import generate_report_claims, parse_model_reply
from model_client import ModelError
from prompt_builder import PROMPT_VERSION

# A small, valid model reply in the claim format from docs/02-design.md.
VALID_CLAIMS = {
    "alert_id": "A-1001",
    "report_type": "full",
    "template_version": "v1",
    "sections": [{
        "section_id": "case_summary",
        "claims": [{
            "claim_id": "C1",
            "text": "The customer's full name is Asha Verma.",
            "type": "identity",
            "value": {"field": "full_name", "value": "Asha Verma"},
            "source_ids": ["CUS-0001"],
        }],
    }],
    "suggestions": {"risk_rating": "high", "recommended_action": "Continue monitoring the account",
                    "reason": "test", "based_on_claim_ids": ["C1"]},
}
VALID_REPLY = json.dumps(VALID_CLAIMS)


def fake_model(reply):
    """Make a fake model function that always returns the given reply."""
    def call(prompt):
        call.last_prompt = prompt  # remember what was sent, so tests can look at it
        return reply
    return call


def run(test_db, tmp_path, model):
    return generate_report_claims("A-1001", model_call=model, db_path=test_db, runs_dir=tmp_path)


def files_in(run_dir):
    return sorted(p.name for p in Path(run_dir).iterdir())


# ---------- valid replies ----------

def test_valid_json_reply_is_parsed(test_db, tmp_path):
    result = run(test_db, tmp_path, fake_model(VALID_REPLY))
    assert result["ok"] is True
    assert result["claims"] == VALID_CLAIMS


def test_reply_in_code_fences_is_parsed(test_db, tmp_path):
    fenced = "```json\n" + VALID_REPLY + "\n```"
    result = run(test_db, tmp_path, fake_model(fenced))
    assert result["ok"] is True
    assert result["claims"] == VALID_CLAIMS


def test_reply_with_text_around_code_fences_is_parsed():
    text = "Here is the report:\n```json\n" + VALID_REPLY + "\n```\nHope this helps."
    data, error = parse_model_reply(text)
    assert error is None and data == VALID_CLAIMS


def test_run_files_are_saved_for_audit(test_db, tmp_path):
    result = run(test_db, tmp_path, fake_model(VALID_REPLY))
    assert files_in(result["run_dir"]) == ["claims.json", "meta.json", "prompt.txt", "raw_reply.txt"]
    meta = json.loads((Path(result["run_dir"]) / "meta.json").read_text())
    assert meta["result"] == "parsed" and meta["alert_id"] == "A-1001"
    assert meta["prompt_version"] == PROMPT_VERSION and meta["template_version"] == "v1"


def test_the_model_receives_the_built_prompt(test_db, tmp_path):
    model = fake_model(VALID_REPLY)
    run(test_db, tmp_path, model)
    assert "Use ONLY the data provided" in model.last_prompt
    assert "TXN-0105" in model.last_prompt


# ---------- bad replies ----------

def test_invalid_reply_gives_clear_error_and_no_guess(test_db, tmp_path):
    result = run(test_db, tmp_path, fake_model("Sorry, I cannot help with that."))
    assert result["ok"] is False
    assert "not valid JSON" in result["error"]
    assert "claims" not in result
    # The raw reply is still saved so we can see what went wrong, but no claims.json.
    assert files_in(result["run_dir"]) == ["meta.json", "prompt.txt", "raw_reply.txt"]


def test_broken_json_inside_fences_still_fails():
    data, error = parse_model_reply('```json\n{"alert_id": "A-1001", "sections": [\n```')
    assert data is None and "not valid JSON" in error


def test_json_that_is_not_an_object_is_rejected():
    data, error = parse_model_reply('[1, 2, 3]')
    assert data is None and "not an object" in error


def test_empty_reply_is_rejected():
    data, error = parse_model_reply("   ")
    assert data is None and "empty" in error


def test_model_error_is_reported_clearly(test_db, tmp_path):
    def failing_model(prompt):
        raise ModelError("Rate limit reached (too many requests or free quota used up).")
    result = run(test_db, tmp_path, failing_model)
    assert result["ok"] is False
    assert "Rate limit" in result["error"]
    assert files_in(result["run_dir"]) == ["meta.json", "prompt.txt"]


def test_unknown_alert_stops_before_calling_the_model(test_db, tmp_path):
    model = fake_model(VALID_REPLY)
    result = generate_report_claims("A-9999", model_call=model, db_path=test_db, runs_dir=tmp_path)
    assert result["ok"] is False and "not found" in result["error"]
    assert not hasattr(model, "last_prompt")   # the model was never called
    assert list(tmp_path.iterdir()) == []       # no run folder was made
