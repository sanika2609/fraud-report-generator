"""
test_model_client.py - tests for app/model_client.py WITHOUT calling the real Gemini.

We replace the internet call (requests.post) with fake answers, so we can test how
each problem (bad key, rate limit, no internet, ...) is explained.
Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import pytest
import requests

import model_client
from model_client import ModelError, generate_text

FAKE_KEY = "fake-key-123"


class FakeResponse:
    """Looks like a requests response, but we decide what is inside."""
    def __init__(self, status_code, data):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Use a temporary .env with a fake key instead of the real one."""
    env = tmp_path / ".env"
    env.write_text(f"MODEL_PROVIDER=gemini\nGEMINI_API_KEY={FAKE_KEY}\n"
                   "GEMINI_MODEL=test-model\nMODEL_TIMEOUT_SECONDS=5\n")
    monkeypatch.setattr(model_client, "ENV_FILE", env)
    monkeypatch.setattr(model_client, "RETRY_WAITS_SECONDS", (0, 0))   # same retries, no real waiting in tests
    for name in ["MODEL_PROVIDER", "GEMINI_API_KEY", "GEMINI_MODEL", "MODEL_TIMEOUT_SECONDS", "GEMINI_FALLBACK_MODEL"]:
        monkeypatch.delenv(name, raising=False)
    return env


def counting_post(responses):
    """A fake requests.post that returns the given responses in order and counts the calls."""
    def post(*args, **kwargs):
        post.calls += 1
        return responses[min(post.calls, len(responses)) - 1]
    post.calls = 0
    return post


GOOD = FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}, "finishReason": "STOP"}]})
BUSY_503 = FakeResponse(503, {"error": {"message": "This model is currently experiencing high demand."}})
BUSY_429 = FakeResponse(429, {"error": {"message": "Resource exhausted"}})


def test_F9_busy_503_then_success_is_retried(env_file, monkeypatch):
    post = counting_post([BUSY_503, GOOD])
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}'
    assert post.calls == 2


def test_F9_rate_limit_429_twice_then_success(env_file, monkeypatch):
    post = counting_post([BUSY_429, BUSY_429, GOOD])
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}'
    assert post.calls == 3


def test_F9_always_busy_gives_up_after_3_tries_with_clear_message(env_file, monkeypatch):
    post = counting_post([BUSY_503])
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ModelError, match=r"server problem \(HTTP 503\).*Tried 3 times") as info:
        generate_text("hello")
    assert post.calls == 3 and FAKE_KEY not in str(info.value)


def test_F9_other_errors_are_not_retried(env_file, monkeypatch):
    for response, expected in [(FakeResponse(404, {"error": {"message": "gone"}}), "was not found"),
                               (FakeResponse(403, {"error": {"message": "denied"}}), "rejected the API key")]:
        post = counting_post([response, GOOD])
        monkeypatch.setattr(requests, "post", post)
        with pytest.raises(ModelError, match=expected):
            generate_text("hello")
        assert post.calls == 1, expected      # stopped at once, no retry


def test_F9_waits_are_20_then_40_seconds():
    assert model_client.RETRY_WAITS_SECONDS == (20, 40) and model_client.BUSY_CODES == (429, 503)


def fake_post(response=None, error=None):
    def post(*args, **kwargs):
        if error:
            raise error
        return response
    return post


def test_good_reply_returns_text(env_file, monkeypatch):
    reply = {"candidates": [{"content": {"parts": [{"text": '{"ok": 1}'}]}, "finishReason": "STOP"}]}
    monkeypatch.setattr(requests, "post", fake_post(FakeResponse(200, reply)))
    assert generate_text("hello") == '{"ok": 1}'


def test_missing_env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(model_client, "ENV_FILE", tmp_path / "no-such.env")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ModelError, match="No .env file found"):
        generate_text("hello")


def test_missing_key(env_file):
    env_file.write_text("GEMINI_API_KEY=\nGEMINI_MODEL=test-model\n")
    with pytest.raises(ModelError, match="GEMINI_API_KEY is missing"):
        generate_text("hello")


@pytest.mark.parametrize("status, data, expected", [
    (400, {"error": {"message": "API key not valid. Please pass a valid API key."}}, "rejected the API key"),
    (403, {"error": {"message": "Permission denied"}}, "rejected the API key"),
    (404, {"error": {"message": "models/test-model is not found"}}, "was not found"),
    (429, {"error": {"message": "Resource exhausted"}}, "Rate limit"),
    (503, {"error": {"message": "Unavailable"}}, "server problem"),
])
def test_http_errors_have_plain_messages(env_file, monkeypatch, status, data, expected):
    monkeypatch.setattr(requests, "post", fake_post(FakeResponse(status, data)))
    with pytest.raises(ModelError, match=expected) as info:
        generate_text("hello")
    assert FAKE_KEY not in str(info.value)  # the key is never shown


def test_404_message_includes_googles_reason(env_file, monkeypatch):
    # Phase 4 fix F-4: the retired-model reason must reach the user; the key must never appear.
    reason = f"This model models/test-model is no longer available to new users. (key {FAKE_KEY})"
    monkeypatch.setattr(requests, "post", fake_post(FakeResponse(404, {"error": {"message": reason}})))
    with pytest.raises(ModelError) as info:
        generate_text("hello")
    message = str(info.value)
    assert "was not found" in message and "no longer available to new users" in message
    assert FAKE_KEY not in message and "***" in message


def test_no_internet(env_file, monkeypatch):
    monkeypatch.setattr(requests, "post", fake_post(error=requests.exceptions.ConnectionError("x")))
    with pytest.raises(ModelError, match="internet"):
        generate_text("hello")


def test_timeout(env_file, monkeypatch):
    monkeypatch.setattr(requests, "post", fake_post(error=requests.exceptions.Timeout("x")))
    with pytest.raises(ModelError, match="did not answer within 5 seconds"):
        generate_text("hello")


def test_blocked_reply(env_file, monkeypatch):
    reply = {"promptFeedback": {"blockReason": "SAFETY"}}
    monkeypatch.setattr(requests, "post", fake_post(FakeResponse(200, reply)))
    with pytest.raises(ModelError, match="blocked"):
        generate_text("hello")


def test_ollama_not_built_yet(env_file):
    env_file.write_text("MODEL_PROVIDER=ollama\n")
    with pytest.raises(ModelError, match="not built yet"):
        generate_text("hello")


# ---------- F-16: backup model when the main model is busy or too slow ----------

def url_post(answers):
    """A fake requests.post that answers by model name (taken from the URL) and records the order."""
    def post(url, *args, **kwargs):
        model = url.split("/models/")[1].split(":")[0]
        post.models.append(model)
        answer = answers[model]
        if isinstance(answer, Exception):
            raise answer
        return answer
    post.models = []
    return post


@pytest.fixture
def env_with_backup(env_file):
    env_file.write_text(env_file.read_text() + "GEMINI_FALLBACK_MODEL=backup-model\n")
    return env_file


def test_F16_busy_main_model_falls_back_to_backup(env_with_backup, monkeypatch):
    post = url_post({"test-model": BUSY_503, "backup-model": GOOD})
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}'
    assert post.models == ["test-model"] * 3 + ["backup-model"]     # 3 tries on the main model, then backup
    assert model_client.last_model_used() == "backup-model"


def test_F16_timeout_on_main_model_also_falls_back(env_with_backup, monkeypatch):
    post = url_post({"test-model": requests.exceptions.Timeout("x"), "backup-model": GOOD})
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}'
    assert post.models == ["test-model", "backup-model"]


def test_F16_main_model_ok_means_backup_never_called(env_with_backup, monkeypatch):
    post = url_post({"test-model": GOOD, "backup-model": BUSY_503})
    monkeypatch.setattr(requests, "post", post)
    generate_text("hello")
    assert post.models == ["test-model"] and model_client.last_model_used() == "test-model"


def test_F16_bad_key_or_missing_model_does_not_use_backup(env_with_backup, monkeypatch):
    for answer in [FakeResponse(403, {"error": {"message": "denied"}}), FakeResponse(404, {"error": {"message": "gone"}})]:
        post = url_post({"test-model": answer, "backup-model": GOOD})
        monkeypatch.setattr(requests, "post", post)
        with pytest.raises(ModelError):
            generate_text("hello")
        assert post.models == ["test-model"]                           # a backup would not fix this


def test_F16_both_busy_gives_one_clear_message_naming_both(env_with_backup, monkeypatch):
    monkeypatch.setattr(requests, "post", url_post({"test-model": BUSY_503, "backup-model": BUSY_429}))
    with pytest.raises(ModelError) as info:
        generate_text("hello")
    message = str(info.value)
    assert "test-model" in message and "backup-model" in message and FAKE_KEY not in message


def test_F16_without_backup_setting_nothing_changes(env_file, monkeypatch):
    post = url_post({"test-model": BUSY_503})
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ModelError, match="Tried 3 times"):
        generate_text("hello")
    assert post.models == ["test-model"] * 3


def test_F16_loop_records_the_model_that_really_answered(env_with_backup, monkeypatch, tmp_path):
    from db_setup import get_connection
    from load_dummy_data import load_all_cases
    from loop import run_report_loop
    db = tmp_path / "loop.db"
    conn = get_connection(db)
    load_all_cases(conn)
    conn.close()
    not_json = FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": "not json"}]}, "finishReason": "STOP"}]})
    monkeypatch.setattr(requests, "post", url_post({"test-model": BUSY_503, "backup-model": not_json}))
    run_report_loop("A-1001", db_path=db, runs_dir=tmp_path / "runs")
    conn = get_connection(db)
    models = {row[0] for row in conn.execute("SELECT model_name FROM loop_runs")}
    conn.close()
    assert models == {"backup-model"}


# ---------- F-17: a short internet drop is retried ----------

def test_F17_connection_drop_then_success_is_retried(env_file, monkeypatch):
    answers = [requests.exceptions.ConnectionError("x"), GOOD]
    def post(*args, **kwargs):
        post.calls += 1
        answer = answers[post.calls - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer
    post.calls = 0
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}' and post.calls == 2


def test_F17_no_internet_at_all_gives_up_after_3_tries(env_file, monkeypatch):
    def post(*args, **kwargs):
        post.calls += 1
        raise requests.exceptions.ConnectionError("x")
    post.calls = 0
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ModelError, match="internet.*Tried 3 times"):
        generate_text("hello")
    assert post.calls == 3


# ---------- F-18: the DAILY free quota is reported plainly and not retried ----------

DAILY_429 = FakeResponse(429, {"error": {
    "message": "You exceeded your current quota.",
    "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}})


def test_F18_daily_quota_stops_at_once_with_reset_time(env_file, monkeypatch):
    post = counting_post([DAILY_429, GOOD])
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ModelError, match="DAILY quota.*test-model.*1:30 PM India time") as info:
        generate_text("hello")
    assert post.calls == 1                                   # waiting would not help, so no retries
    assert "Wait a minute" not in str(info.value) and FAKE_KEY not in str(info.value)


def test_F18_per_minute_limit_still_says_wait_a_minute_and_retries(env_file, monkeypatch):
    post = counting_post([BUSY_429])
    monkeypatch.setattr(requests, "post", post)
    with pytest.raises(ModelError, match="Wait a minute.*Tried 3 times"):
        generate_text("hello")
    assert post.calls == 3


def test_F18_daily_quota_on_main_model_goes_straight_to_backup(env_with_backup, monkeypatch):
    post = url_post({"test-model": DAILY_429, "backup-model": GOOD})
    monkeypatch.setattr(requests, "post", post)
    assert generate_text("hello") == '{"ok": 1}'
    assert post.models == ["test-model", "backup-model"]     # one try on the main model, then the backup
