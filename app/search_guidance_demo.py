"""
search_guidance_demo.py - asks the guidance store a question and prints the matching chunks.

Run from the project folder (after: python app/ingest_knowledge.py):
    .\\.venv\\Scripts\\python app/search_guidance_demo.py "when must a case be reported"
    .\\.venv\\Scripts\\python app/search_guidance_demo.py "best pizza in town"        (should find nothing)
    .\\.venv\\Scripts\\python app/search_guidance_demo.py --fake "..."                (if you ingested with --fake)

"distance" shows how close a chunk is: 0 = same meaning, 1 = unrelated. Chunks farther than the
limit (MAX_DISTANCE in vector_store.py) are not shown, so an unrelated question returns nothing.
"""

import argparse
import sys
import textwrap

from vector_store import MAX_DISTANCE, GuidanceError, WordHashEmbedding, search_guidance


def main():
    parser = argparse.ArgumentParser(description="Search the guidance store.")
    parser.add_argument("question")
    parser.add_argument("-n", type=int, default=3, help="how many chunks at most (default 3)")
    parser.add_argument("--fake", action="store_true", help="use fake offline embeddings")
    parser.add_argument("--max-distance", type=float, default=None, help=f"default {MAX_DISTANCE}")
    args = parser.parse_args()

    limit = args.max_distance if args.max_distance is not None else (0.8 if args.fake else MAX_DISTANCE)
    try:
        matches = search_guidance(args.question, n=args.n, max_distance=limit,
                                  embedding_function=WordHashEmbedding() if args.fake else None)
    except GuidanceError as error:
        print("ERROR:", error)
        sys.exit(1)

    print(f'Question: "{args.question}"   (distance limit {limit})')
    if not matches:
        print("\nNo guidance matches closely enough. Nothing is returned - nothing is made up.")
        return
    for m in matches:
        print(f"\n[{m['doc_id']} chunk {m['chunk_no']}] {m['doc_type']} - {m['title']}   distance {m['distance']}")
        print(textwrap.fill(m["text"], width=100, initial_indent="    ", subsequent_indent="    "))


if __name__ == "__main__":
    main()
