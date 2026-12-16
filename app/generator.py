"""
generator.py - drafts the report claims for one alert using the model.

Main function:  generate_report_claims(alert_id)

Steps: collect the case -> build the timeline -> build the prompt ->
       call the model -> read the reply as JSON -> save the run.

It does NOT check the claims (that is Step 6). Every run is saved in
runs/<alert_id>/<date-time>/ so it can be inspected and audited later:
    prompt.txt      exactly what was sent to the model
    raw_reply.txt   exactly what the model sent back
    claims.json     the parsed JSON (only if parsing worked)
    meta.json       when, which model, which prompt/template version, result
"""

import json
import re
from datetime import datetime
from pathlib import Path

from collector import collect_case
from model_client import ModelError, generate_text, get_model_info
from prompt_builder import PROMPT_VERSION, build_prompt, load_template
from timeline import build_timeline
from vector_store import guidance_for_case

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"


def guidance_summary(guidance):
    """What guidance a run used, for meta.json: the status and the chunk IDs (e.g. GL-02#1)."""
    return {"status": guidance["status"],
            "chunks": [f"{c['doc_id']}#{c['chunk_no']}" for c in guidance["chunks"]]}


def generate_report_claims(alert_id, model_call=None, db_path=None, runs_dir=None):
    """Draft the claims for one alert.

    model_call: the function that talks to the model. Normally generate_text;
                tests pass a fake one so no real model is called.
    Returns {"ok": True, "claims": {...}, "run_dir": "..."}
         or {"ok": False, "error": "...", "run_dir": "..." (if a run was saved)}
    """
    started_at = _now()
    case = collect_case(alert_id, db_path=db_path)
    if not case["ok"]:
        return {"ok": False, "error": case["error"]}  # nothing was sent, nothing to save

    guidance = guidance_for_case(case)  # Step 9: guidelines/past reports for wording only (never case facts)
    prompt = build_prompt(case, build_timeline(case), guidance)
    run_dir = _new_run_dir(runs_dir or RUNS_DIR, case["alert_id"])

    meta = {
        "alert_id": case["alert_id"],
        "started_at": started_at,
        "model": model_info(model_call),
        "prompt_version": PROMPT_VERSION,
        "template_version": load_template()["template_version"],
        "guidance": guidance_summary(guidance),
    }

    claims, error, kind, _raw = call_model_and_parse(prompt, model_call, run_dir)
    result = _finish(run_dir, meta, kind, error)
    if claims is not None:
        result["claims"] = claims
    return result


def call_model_and_parse(prompt, model_call, folder):
    """Send one prompt, read the reply as JSON, and save everything in `folder`.

    Used by generate_report_claims() and by the retry loop (loop.py) for every attempt.
    Saves: prompt.txt, raw_reply.txt (if a reply came), claims.json (if it parsed).
    Returns (claims or None, error message or None, kind, raw reply or None)
    where kind is "parsed", "invalid_json" or "model_error".
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "prompt.txt", prompt)

    # 1. Call the model.
    try:
        if model_call is None:
            raw_reply = generate_text(prompt, json_output=True)
        else:
            raw_reply = model_call(prompt)
    except ModelError as error:
        return None, str(error), "model_error", None
    _write(folder / "raw_reply.txt", raw_reply)

    # 2. Read the reply as JSON (no guessing).
    claims, error = parse_model_reply(raw_reply)
    if error:
        return None, error, "invalid_json", raw_reply

    _write(folder / "claims.json", json.dumps(claims, indent=2, ensure_ascii=False))
    return claims, None, "parsed", raw_reply


def model_info(model_call):
    """Which model is used, for saving with each run (never includes the key)."""
    if model_call is None:
        return get_model_info()
    return {"provider": "custom", "model": getattr(model_call, "model_name", "test/fake")}


def parse_model_reply(text):
    """Turn the model's reply into a Python dictionary.

    Returns (data, None) on success, or (None, "error message") on failure.
    Only one repair is allowed: removing ``` code fences. Nothing else is guessed.
    """
    if text is None or not text.strip():
        return None, "The model reply is empty."

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        cleaned = strip_code_fences(text)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as error:
            return None, (f"The model reply is not valid JSON (line {error.lineno}, column {error.colno}: "
                          f"{error.msg}). Nothing was guessed. See raw_reply.txt in the run folder.")

    if not isinstance(data, dict):
        return None, f"The model reply is JSON but not an object {{...}} (it is a {type(data).__name__})."
    return data, None


def strip_code_fences(text):
    """If the text contains a ```json ... ``` block, return what is inside it. Otherwise return the text."""
    match = re.search(r"```[a-zA-Z]*\s*\n?(.*?)```", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text.strip()


# ---------- small helpers ----------

def _now():
    return datetime.now().isoformat(timespec="seconds")


def new_run_dir(base, alert_id):
    """Public name, used by loop.py."""
    return _new_run_dir(base or RUNS_DIR, alert_id)


def _new_run_dir(base, alert_id):
    """Create runs/<alert_id>/<YYYYMMDD-HHMMSS>/ (adds -2, -3 ... if it already exists)."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = Path(base) / alert_id / stamp
    n = 2
    while run_dir.exists():
        run_dir = Path(base) / alert_id / f"{stamp}-{n}"
        n += 1
    run_dir.mkdir(parents=True)
    return run_dir


def _write(path, text):
    path.write_text(text, encoding="utf-8")


def _finish(run_dir, meta, result, error):
    """Write meta.json and build the return value."""
    meta.update({"finished_at": _now(), "result": result, "error": error})
    run_dir.mkdir(parents=True, exist_ok=True)
    _write(run_dir / "meta.json", json.dumps(meta, indent=2))
    output = {"ok": error is None, "run_dir": str(run_dir)}
    if error:
        output["error"] = error
    return output
