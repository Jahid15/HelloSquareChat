"""Build the FAISS text and image indexes from data/shop.

Usage:  python -m scripts.build_index [--text-only]
Run after changing products.json, policies.md, faq.md or product media.
Output: data/index/{text,image}.faiss + .json
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.rag.index import build_image_index, build_text_index  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--text-only", action="store_true")
    a = ap.parse_args()
    t = time.time()
    print(f"text index: {build_text_index()} chunks ({time.time() - t:.1f}s)")
    if not a.text_only:
        t = time.time()
        print(f"image index: {build_image_index()} images ({time.time() - t:.1f}s)")


if __name__ == "__main__":
    main()
