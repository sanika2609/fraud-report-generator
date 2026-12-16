"""
ingest_knowledge.py - (re)builds the guidance store from the documents in data/knowledge/.

Run from the project folder:
    .\\.venv\\Scripts\\python app/ingest_knowledge.py            local embedding model (downloads ~80 MB once)
    .\\.venv\\Scripts\\python app/ingest_knowledge.py --fake     fake offline embeddings (quick demo, no download)

Run it again whenever a document in data/knowledge/ changes. It always starts fresh.
If you ingest with --fake, also search with --fake (both sides must use the same embeddings).
"""

import argparse
import sys

from vector_store import CHROMA_DIR, KNOWLEDGE_DIR, GuidanceError, WordHashEmbedding, ingest_documents


def main():
    parser = argparse.ArgumentParser(description="Build the guidance store (ChromaDB) from data/knowledge/.")
    parser.add_argument("--fake", action="store_true", help="use fake offline embeddings (no download)")
    args = parser.parse_args()

    if not args.fake:
        print("Using the local embedding model. The first time, it downloads about 80 MB - please wait.")
    try:
        result = ingest_documents(embedding_function=WordHashEmbedding() if args.fake else None)
    except GuidanceError as error:
        print("ERROR:", error)
        sys.exit(1)
    print(f"Stored {result['chunks']} chunks from {result['documents']} documents")
    print(f"  from: {KNOWLEDGE_DIR}")
    print(f"  into: {CHROMA_DIR}")


if __name__ == "__main__":
    main()
