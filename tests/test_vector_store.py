"""
test_vector_store.py - ChromaDB ingest and search with FAKE offline embeddings (no download, no API),
and the GUIDANCE part of the prompt.

Run:  python -m pytest -v   (using the .venv Python - see docs/03-development.md)
"""

import json

import pytest

from collector import collect_case
from prompt_builder import build_prompt
from timeline import build_timeline
from vector_store import (WordHashEmbedding, guidance_for_case, ingest_documents, search_guidance,
                          split_into_chunks)

FAKE_LIMIT = 0.8   # the fake word-overlap embedding needs its own "close enough" limit


@pytest.fixture
def store(tmp_path):
    """A temporary guidance store built from data/knowledge/ with fake embeddings."""
    folder = tmp_path / "chroma"
    result = ingest_documents(store_dir=folder, embedding_function=WordHashEmbedding())
    return folder, result


def search(store, question, n=3):
    return search_guidance(question, n=n, store_dir=store[0], embedding_function=WordHashEmbedding(),
                           max_distance=FAKE_LIMIT)


def test_ingest_stores_every_document_in_chunks(store):
    _, result = store
    assert result["documents"] == 7       # GL-01..GL-04, PR-01..PR-03
    assert result["chunks"] > 7           # documents are split into several chunks


def test_clear_question_returns_the_expected_document(store):
    matches = search(store, "when must a case be reported")
    assert matches and matches[0]["doc_id"] == "GL-01"
    assert matches[0]["doc_type"] == "guideline" and isinstance(matches[0]["chunk_no"], int)
    assert matches[0]["text"]             # real stored text, with its document ID

    timeline = search(store, "describe the timeline in time order")
    assert timeline[0]["doc_id"] == "GL-02"


def test_question_with_no_good_match_returns_nothing(store):
    assert search(store, "best pizza in town") == []
    assert search(store, "") == []


def test_reingest_does_not_duplicate(store):
    folder, first = store
    second = ingest_documents(store_dir=folder, embedding_function=WordHashEmbedding())
    assert second == first
    matches = search(store, "when must a case be reported", n=10)
    keys = [(m["doc_id"], m["chunk_no"]) for m in matches]
    assert len(keys) == len(set(keys))


def test_chunks_are_small_paragraphs():
    text = "First paragraph.\n\nSecond paragraph. " + "A long sentence goes here. " * 40
    chunks = split_into_chunks(text, max_chars=200)
    assert chunks[0] == "First paragraph."
    assert all(len(c) <= 200 for c in chunks)


def test_missing_store_gives_no_guidance_but_does_not_fail(test_db, tmp_path):
    case = collect_case("A-1001", db_path=test_db)
    guidance = guidance_for_case(case, store_dir=tmp_path / "nothing-here")
    assert guidance["chunks"] == [] and guidance["status"].startswith("unavailable")


def test_guidance_for_case_returns_labelled_chunks(store, test_db):
    case = collect_case("A-1003", db_path=test_db)
    guidance = guidance_for_case(case, store_dir=store[0], embedding_function=WordHashEmbedding(),
                                 max_distance=FAKE_LIMIT)
    assert guidance["status"] == "ok"
    assert 0 < len(guidance["chunks"]) <= 6
    assert all(c["doc_id"][:3] in ("GL-", "PR-") for c in guidance["chunks"])


# ---------- the GUIDANCE part of the prompt ----------

def test_prompt_contains_guidance_part_with_document_ids(store, test_db):
    case = collect_case("A-1001", db_path=test_db)
    guidance = guidance_for_case(case, store_dir=store[0], embedding_function=WordHashEmbedding(),
                                 max_distance=FAKE_LIMIT)
    prompt = build_prompt(case, build_timeline(case), guidance)
    assert "=== GUIDANCE (wording, structure and reporting rules ONLY - NOT evidence" in prompt
    for chunk in guidance["chunks"]:
        assert f"[{chunk['doc_id']} | {chunk['doc_type']} |" in prompt
    assert 'NEVER put a guidance document ID (GL-.., PR-..) in "source_ids"' in prompt
    assert "NEVER copy any name, amount, account, date or fact from a past" in prompt
    assert '"guidance_ids"' in prompt
    # Case facts still come from the SQL case data in the same prompt.
    assert "TXN-0105" in prompt and "Asha Verma" in prompt


def test_prompt_without_guidance_says_so(test_db):
    case = collect_case("A-1001", db_path=test_db)
    prompt = build_prompt(case, build_timeline(case), None)
    assert "No guidance available for this run." in prompt


def test_guidance_store_never_contains_case_data(store):
    # Case data must never be in ChromaDB: no case record ID or customer name may be found in it.
    matches = search(store, "Asha Verma TXN-0105 Rohan Mehta Kiran Traders", n=50)
    text = json.dumps(matches)
    for case_value in ["Asha Verma", "TXN-0105", "Rohan Mehta", "999900110001"]:
        assert case_value not in text
