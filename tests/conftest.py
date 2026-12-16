"""
conftest.py - shared test setup. pytest reads this file automatically.

It builds a TEMPORARY database from the dummy case files once per test run,
so the tests never touch the real data/fraud_poc.db.
"""

import json
from pathlib import Path

import pytest

from db_setup import get_connection
from load_dummy_data import load_all_cases

EXPECTED_DIR = Path(__file__).resolve().parent.parent / "data" / "expected"
ALL_ALERT_IDS = ["A-1001", "A-1002", "A-1003", "A-1004", "A-1005", "A-1006", "A-1007", "A-1008"]


@pytest.fixture(scope="session")
def test_db(tmp_path_factory):
    """Create a fresh temporary database with all 8 dummy cases. Returns its path."""
    db_path = tmp_path_factory.mktemp("db") / "test_fraud.db"
    conn = get_connection(db_path)
    load_all_cases(conn)
    conn.close()
    return db_path


@pytest.fixture(autouse=True)
def no_real_guidance_store(tmp_path, monkeypatch):
    """Step 9: every test uses an EMPTY, temporary guidance-store location, never your real data/chroma/.
    (Tests that need a store build their own with fake embeddings.)"""
    import vector_store
    monkeypatch.setattr(vector_store, "CHROMA_DIR", tmp_path / "no-chroma-store")


def load_expected(alert_id):
    """Read the answer-key file for one case from data/expected/."""
    return json.loads((EXPECTED_DIR / f"{alert_id}.json").read_text(encoding="utf-8"))
