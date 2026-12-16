"""
model_client.py - the ONLY file in the project that talks to an AI model.

To swap the model later (e.g. a local Ollama model), change only this file.
The rest of the app just calls:   generate_text(prompt)  ->  reply text

Settings come from the .env file in the project folder (see .env.example):
    MODEL_PROVIDER, GEMINI_API_KEY, GEMINI_MODEL, MODEL_TIMEOUT_SECONDS,
    GEMINI_FALLBACK_MODEL (optional backup model, used only when the main model is busy or too slow)
The API key is never written in code and never printed.
"""

import os
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Phase 4 fix F-9: when Google is only BUSY (429 rate limit, 503 high demand), wait and try again.
# One wait per extra try: after 20 s, then after 40 s (so at most 3 tries). Other errors stop at once.
BUSY_CODES = (429, 503)
RETRY_WAITS_SECONDS = (20, 40)

# Fix F-16: which model really answered the last call (main or backup), so every run records it.
_last_used = {"model": None}


class ModelError(Exception):
    """Any problem talking to the model. The message is written for humans.

    busy=True means Google was only busy/slow (429, 503, timeout): another model may still answer.
    Bad key, missing model, no internet etc. are busy=False: a backup model would not help."""

    def __init__(self, message, busy=False):
        super().__init__(message)
        self.busy = busy


def _settings():
    """Read the settings from .env (re-read each call, so edits apply straight away)."""
    load_dotenv(ENV_FILE, override=True)
    return {
        "provider": os.getenv("MODEL_PROVIDER", "gemini").strip().lower(),
        "api_key": os.getenv("GEMINI_API_KEY", "").strip(),
        "model": os.getenv("GEMINI_MODEL", "").strip(),
        "fallback": os.getenv("GEMINI_FALLBACK_MODEL", "").strip(),
        "timeout": float(os.getenv("MODEL_TIMEOUT_SECONDS", "30")),
    }


def get_model_info():
    """Provider and model name, for saving with each run. Never includes the key."""
    s = _settings()
    info = {"provider": s["provider"], "model": s["model"] or "(not set)"}
    if s["fallback"]:
        info["fallback"] = s["fallback"]
    return info


def last_model_used():
    """The model that answered the most recent successful call (None if no call succeeded yet)."""
    return _last_used["model"]


def generate_text(prompt, json_output=False):
    """Send the prompt to the model and return its reply as text.

    json_output=True asks the model to reply with JSON only.
    Raises ModelError with a plain message if anything goes wrong.
    """
    s = _settings()
    if s["provider"] == "gemini":
        _last_used["model"] = None
        try:
            text = _call_gemini(prompt, s, json_output, s["model"])
            _last_used["model"] = s["model"]
            return text
        except ModelError as error:
            # Fix F-16: main model busy or too slow even after its retries -> try the backup model ONCE.
            if not (error.busy and s["fallback"] and s["fallback"] != s["model"]):
                raise
            try:
                text = _call_gemini(prompt, s, json_output, s["fallback"])
            except ModelError as backup_error:
                raise ModelError(f"{error} Backup model '{s['fallback']}' also failed: {backup_error}",
                                 busy=backup_error.busy) from None
            _last_used["model"] = s["fallback"]
            return text
    if s["provider"] == "ollama":
        raise ModelError("The Ollama (local model) option is planned but not built yet. "
                         "Set MODEL_PROVIDER=gemini in .env for now.")
    raise ModelError(f"Unknown MODEL_PROVIDER '{s['provider']}' in .env. Use 'gemini'.")


# ---------- Gemini ----------

def _call_gemini(prompt, s, json_output, model):
    if not ENV_FILE.exists():
        raise ModelError("No .env file found. Copy .env.example to .env and add your Gemini API key.")
    if not s["api_key"] or s["api_key"] == "paste-your-key-here":
        raise ModelError("GEMINI_API_KEY is missing in .env. Add your key from Google AI Studio.")
    if not model:
        raise ModelError("GEMINI_MODEL is missing in .env (for example: gemini-3.5-flash).")

    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0},  # 0 = most predictable answers
    }
    if json_output:
        body["generationConfig"]["responseMimeType"] = "application/json"

    waits = list(RETRY_WAITS_SECONDS)
    while True:
        try:
            response = requests.post(
                GEMINI_URL.format(model=model),
                headers={"x-goog-api-key": s["api_key"], "Content-Type": "application/json"},
                json=body,
                timeout=s["timeout"],
            )
        except requests.exceptions.Timeout:
            raise ModelError(f"The model '{model}' did not answer within {s['timeout']:.0f} seconds. Try again, "
                             "or raise MODEL_TIMEOUT_SECONDS in .env.", busy=True) from None
        except requests.exceptions.ConnectionError:
            # Fix F-17: a short internet drop is treated like "busy": wait and try again (same waits).
            if waits:
                time.sleep(waits.pop(0))
                continue
            raise ModelError(f"Could not reach Gemini. Check your internet connection. "
                             f"(Tried {len(RETRY_WAITS_SECONDS) + 1} times.)", busy=True) from None
        except requests.exceptions.RequestException as error:
            raise ModelError(f"Request to Gemini failed: {type(error).__name__}.") from None

        # Fix F-18: when the DAILY free quota is used up, waiting 20 or 40 seconds cannot help,
        # so stop retrying at once (this also stops wasting requests). The backup model may still answer.
        if response.status_code in BUSY_CODES and waits and not _is_daily_quota(response):
            time.sleep(waits.pop(0))   # Google is only busy: wait, then try the same request again
            continue
        break

    if response.status_code != 200:
        message = _explain_http_error(response, model, s["api_key"])
        busy = response.status_code in BUSY_CODES
        if busy and not _is_daily_quota(response):
            message += f" (Tried {len(RETRY_WAITS_SECONDS) + 1} times with '{model}'.)"
        raise ModelError(message, busy=busy)

    return _extract_text(response)


def _is_daily_quota(response):
    """True if Google's 429 says the free DAILY limit is used up (not just 'too many per minute').

    Google names the limit in the error, e.g. quotaId 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'."""
    if response.status_code != 429:
        return False
    try:
        text = str(response.json())
    except ValueError:
        return False
    return "PerDay" in text or "per day" in text.lower()


def _explain_http_error(response, model, api_key=""):
    """Turn an HTTP error code into a plain message (without the key)."""
    try:
        detail = response.json().get("error", {}).get("message", "")
    except ValueError:
        detail = ""
    if api_key:
        detail = detail.replace(api_key, "***")  # safety net: never show the key, even if Google echoed it
    code = response.status_code
    if code in (401, 403) or (code == 400 and "API key" in detail):
        return "Gemini rejected the API key. Check GEMINI_API_KEY in .env."
    if code == 404:
        # Phase 4 fix F-4: include Google's own reason (e.g. "no longer available to new users").
        reason = f" Google says: {detail[:250]}" if detail else ""
        return f"Model '{model}' was not found. Check GEMINI_MODEL in .env.{reason}"
    if code == 429 and _is_daily_quota(response):
        # Fix F-18: say plainly that only waiting for the daily reset (or a paid plan) helps.
        return (f"The free DAILY quota for model '{model}' is used up. It resets at midnight US Pacific time "
                "(about 1:30 PM India time; 12:30 PM during US summer time). Try again after that, "
                "or turn on billing for the key in Google AI Studio.")
    if code == 429:
        return "Rate limit reached (too many requests in a short time). Wait a minute and try again."
    if code >= 500:
        return f"Gemini had a server problem (HTTP {code}). Try again in a few minutes."
    return f"Gemini refused the request (HTTP {code}): {detail[:200]}"


def _extract_text(response):
    """Pull the reply text out of Gemini's JSON answer."""
    try:
        data = response.json()
    except ValueError:
        raise ModelError("Gemini sent back something that is not JSON.") from None

    block = data.get("promptFeedback", {}).get("blockReason")
    if block:
        raise ModelError(f"Gemini blocked the request (reason: {block}).")

    candidates = data.get("candidates") or []
    if not candidates:
        raise ModelError("Gemini returned no answer.")
    parts = candidates[0].get("content", {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts)
    if not text.strip():
        reason = candidates[0].get("finishReason", "unknown")
        raise ModelError(f"Gemini returned an empty answer (finish reason: {reason}).")
    if candidates[0].get("finishReason") == "MAX_TOKENS":
        raise ModelError("Gemini's answer was cut off because it was too long (MAX_TOKENS).")
    return text
