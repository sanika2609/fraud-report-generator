"""
vector_store.py - ALL ChromaDB code lives in this one file, so the vector database can be swapped later.

What it is for: finding the most relevant pieces of the bank's GUIDELINES and PAST REPORTS
(dummy text documents in data/knowledge/) to help the model with wording, structure and
reporting rules.
What it is NOT for: case data. Transactions, KYC/AML, devices and logs ALWAYS come from SQL
(collector.py). They are never put into ChromaDB.

    ingest_documents()            split every document into chunks and store them (fresh each time)
    search_guidance(query, n=3)   best matching chunks with their document IDs, or [] if nothing is close
    guidance_for_case(case_data)  the guidance chunks for one case's prompt (never fails the report)

The store is a local folder, data/chroma/ (not saved in Git). Telemetry (usage reporting) is OFF.
"""

import hashlib
import math
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")  # must be set before chromadb is imported

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "checks") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "checks"))  # the checks folder has the shared knowledge-file reader
from report_checks import load_knowledge  # noqa: E402

KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge"
CHROMA_DIR = PROJECT_ROOT / "data" / "chroma"
COLLECTION_NAME = "guidance_v1"

MAX_CHUNK_CHARS = 500        # one chunk is about one paragraph
# Cosine distance: 0 = same meaning, 1 = unrelated. Farther than this = "no match".
# Chosen in Step 9 by testing the local model: good matches were 0.29-0.56, unrelated questions 0.80+.
MAX_DISTANCE = 0.60
MAX_CHUNKS_PER_CASE = 6      # at most this many guidance chunks go into one prompt
# Fixed questions asked for every case, plus one built from the alert itself.
CASE_QUERIES = [
    "how to describe the timeline of events in time order",
    "how to word findings without stating the root cause as a fact",
    "what each report section must contain",
    "when a case is reportable or should be escalated",
]


class GuidanceError(Exception):
    """The guidance store cannot be used (not ingested yet, or ChromaDB problem)."""


# ---------- embeddings (swappable) ----------

def default_embedding_function():
    """ChromaDB's built-in LOCAL model (all-MiniLM-L6-v2). Runs on this computer; no API key.
    The first use downloads the model once (about 80 MB) into your user cache folder."""
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
    return DefaultEmbeddingFunction()


class WordHashEmbedding:
    """A FAKE, offline embedding for tests and quick demos - NOT a real language model.

    It turns text into numbers by counting its words (simple word overlap), so tests never
    download anything and always give the same result.
    """
    STOPWORDS = {"the", "and", "for", "are", "was", "when", "what", "how", "must", "with", "this", "that",
                 "from", "into", "not", "its", "each", "any", "been", "has", "have", "does", "should"}

    def __init__(self, dims=4096):
        self.dims = dims  # many slots, so different words rarely share one and look "similar" by accident

    def __call__(self, input):  # ChromaDB calls the function with a list of texts named "input"
        return [self._embed(text) for text in input]

    def _embed(self, text):
        vector = [0.0] * self.dims
        for word in re.findall(r"[a-z]{3,}", text.lower()):
            if word in self.STOPWORDS:
                continue
            for suffix in ("ing", "able", "ed", "es", "s"):   # report/reported/reportable -> report
                if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                    word = word[: -len(suffix)]
                    break
            index = int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dims
            vector[index] += 1.0
        length = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / length for v in vector]


def get_embedding_function():
    """Pick the embedding function from .env: EMBEDDING_PROVIDER=local (default) or fake."""
    if os.getenv("EMBEDDING_PROVIDER", "local").strip().lower() == "fake":
        return WordHashEmbedding()
    return default_embedding_function()


# ---------- chunking ----------

def split_into_chunks(text, max_chars=MAX_CHUNK_CHARS):
    """Split a document into chunks: one paragraph each; long paragraphs are split at sentence ends."""
    chunks = []
    for paragraph in [p.strip() for p in text.split("\n\n") if p.strip()]:
        if len(paragraph) <= max_chars:
            chunks.append(paragraph)
            continue
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            if current and len(current) + len(sentence) + 1 > max_chars:
                chunks.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            chunks.append(current)
    return chunks


# ---------- store ----------

def _client(store_dir):
    import chromadb
    from chromadb.config import Settings
    return chromadb.PersistentClient(path=str(store_dir), settings=Settings(anonymized_telemetry=False))


def ingest_documents(knowledge_dir=None, store_dir=None, embedding_function=None):
    """Read every document, split it into chunks, and store them. Starts fresh each time (no duplicates).
    Returns {"documents": n, "chunks": m}."""
    docs = load_knowledge(knowledge_dir or KNOWLEDGE_DIR)
    if not docs:
        raise GuidanceError(f"No documents found in {knowledge_dir or KNOWLEDGE_DIR}.")
    client = _client(store_dir or CHROMA_DIR)
    try:
        client.delete_collection(COLLECTION_NAME)  # remove the old copy so re-ingesting never duplicates
    except Exception:
        pass
    collection = client.create_collection(COLLECTION_NAME, embedding_function=embedding_function or get_embedding_function(),
                                          metadata={"hnsw:space": "cosine"})
    ids, texts, metadatas = [], [], []
    for doc in docs:
        for number, chunk in enumerate(split_into_chunks(doc["text"]), start=1):
            ids.append(f"{doc['doc_id']}#{number}")
            texts.append(chunk)
            metadatas.append({"doc_id": doc["doc_id"], "chunk_no": number, "doc_type": doc["doc_type"],
                              "title": doc["title"]})
    collection.add(ids=ids, documents=texts, metadatas=metadatas)
    return {"documents": len(docs), "chunks": len(ids)}


def search_guidance(query, n=3, store_dir=None, embedding_function=None, max_distance=MAX_DISTANCE):
    """Return up to n chunks that closely match the query, best first:
        [{"doc_id", "doc_type", "title", "chunk_no", "text", "distance"}, ...]
    Chunks farther away than max_distance are dropped, so an unrelated question returns [].
    Only stored text is returned - nothing is written or made up."""
    store_dir = Path(store_dir or CHROMA_DIR)
    if not store_dir.exists():
        raise GuidanceError("The guidance store does not exist yet. Run: python app/ingest_knowledge.py")
    try:
        collection = _client(store_dir).get_collection(
            COLLECTION_NAME, embedding_function=embedding_function or get_embedding_function())
    except Exception as error:
        raise GuidanceError(f"The guidance store cannot be opened ({type(error).__name__}). "
                            f"Run: python app/ingest_knowledge.py") from None
    count = collection.count()
    if count == 0 or not query.strip():
        return []
    result = collection.query(query_texts=[query], n_results=min(n, count))
    matches = []
    for text, meta, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        if distance <= max_distance:
            matches.append({**meta, "text": text, "distance": round(float(distance), 3)})
    return matches


def guidance_for_case(case_data, store_dir=None, embedding_function=None, max_distance=MAX_DISTANCE):
    """Guidance chunks for one case's prompt. Never stops the report: if the store cannot be used,
    it returns status "unavailable" and no chunks.
    Returns {"status": "ok" | "unavailable: <reason>", "chunks": [...]}"""
    alert = case_data["alert"]
    queries = CASE_QUERIES + [f"{alert.get('alert_type', '')}: {alert.get('alert_reason', '')}"]
    if not Path(store_dir or CHROMA_DIR).exists():
        return {"status": "unavailable: the guidance store does not exist yet (run app/ingest_knowledge.py)",
                "chunks": []}
    best = {}
    try:
        ef = embedding_function or get_embedding_function()
        for query in queries:
            for match in search_guidance(query, n=3, store_dir=store_dir, embedding_function=ef,
                                         max_distance=max_distance):
                key = (match["doc_id"], match["chunk_no"])
                if key not in best or match["distance"] < best[key]["distance"]:
                    best[key] = match
    except GuidanceError as error:
        return {"status": f"unavailable: {error}", "chunks": []}
    except Exception as error:  # e.g. ChromaDB not installed, or the model could not be downloaded
        return {"status": f"unavailable: {type(error).__name__}: {error}", "chunks": []}
    chunks = sorted(best.values(), key=lambda m: (m["distance"], m["doc_id"], m["chunk_no"]))
    return {"status": "ok", "chunks": chunks[:MAX_CHUNKS_PER_CASE]}
