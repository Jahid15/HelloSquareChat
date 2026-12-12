"""Retrieval evaluation (no LLM cost).

Usage:  python -m eval.evaluate_retrieval
Text:  data/eval/text_queries.json  -> Hit@1, Hit@k, MRR per language, and context recall
       (did the final context sent to Claude contain an expected chunk, after keyword boosting).
Image: data/eval/images/<SKU>/*     -> Top-1 / Top-3 accuracy and the similarity threshold that
       separates correct from wrong matches.
Writes docs/results/retrieval_eval.json and prints a Markdown summary.
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import REPO_DIR, get_settings  # noqa: E402
from app.rag.index import search_image, search_text  # noqa: E402
from app.rag.knowledge import IMAGE_EXT  # noqa: E402
from app.rag.retriever import retrieve  # noqa: E402


def eval_text() -> dict:
    k = get_settings().text_top_k
    queries = json.loads((get_settings().data_dir / "eval" / "text_queries.json").read_text(encoding="utf-8"))
    per_lang = defaultdict(lambda: {"n": 0, "hit1": 0, "hitk": 0, "mrr": 0.0, "ctx": 0})
    misses, times = [], []
    for item in queries:
        t = time.perf_counter()
        hits = [h["id"] for h in search_text(item["q"], k)]
        times.append((time.perf_counter() - t) * 1000)
        ctx_ids = {h["id"] for h in retrieve(item["q"], None).text_hits}
        exp = set(item["expect"])
        rank = next((i + 1 for i, h in enumerate(hits) if h in exp), None)
        for key in (item["lang"], "all"):
            s = per_lang[key]
            s["n"] += 1
            s["hit1"] += rank == 1
            s["hitk"] += rank is not None
            s["mrr"] += 1 / rank if rank else 0
            s["ctx"] += bool(exp & ctx_ids)
        if not rank:
            misses.append({"q": item["q"], "expected": item["expect"], "got": hits})
    out = {}
    for lang, s in per_lang.items():
        n = s["n"]
        out[lang] = {"n": n, "hit@1": round(s["hit1"] / n, 3), f"hit@{k}": round(s["hitk"] / n, 3),
                     "mrr": round(s["mrr"] / n, 3), "context_recall": round(s["ctx"] / n, 3)}
    times.sort()
    return {"by_language": out, "misses": misses, "median_ms": round(times[len(times) // 2], 1), "k": k}


def eval_images() -> dict:
    root = get_settings().data_dir / "eval" / "images"
    rows, times = [], []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() not in IMAGE_EXT:
                continue
            t = time.perf_counter()
            matches = search_image(Image.open(f))
            times.append((time.perf_counter() - t) * 1000)
            rows.append({"file": f.name, "truth": folder.name, "top1": matches[0].sku, "score": matches[0].score,
                         "top3": [m.sku for m in matches]})
    if not rows:
        return {"n": 0}
    n = len(rows)
    correct = [r["score"] for r in rows if r["top1"] == r["truth"]]
    wrong = [r["score"] for r in rows if r["top1"] != r["truth"]]
    # pick the threshold that maximises (correct above) + (wrong below)
    best = max((sum(c >= t for c in correct) + sum(w < t for w in wrong), t)
               for t in [x / 100 for x in range(50, 100)])
    times.sort()
    return {
        "n": n,
        "top1_accuracy": round(len(correct) / n, 3),
        "top3_accuracy": round(sum(r["truth"] in r["top3"] for r in rows) / n, 3),
        "mean_score_correct": round(sum(correct) / len(correct), 3) if correct else None,
        "mean_score_wrong": round(sum(wrong) / len(wrong), 3) if wrong else None,
        "suggested_threshold": best[1],
        "median_ms": round(times[len(times) // 2], 1),
        "errors": [r for r in rows if r["top1"] != r["truth"]],
    }


def main() -> None:
    res = {"text": eval_text(), "image": eval_images()}
    out = REPO_DIR / "docs" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "retrieval_eval.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")

    t = res["text"]
    k = t["k"]
    print(f"## Text retrieval (k={k}, median {t['median_ms']} ms)\n")
    print(f"| Language | n | Hit@1 | Hit@{k} | MRR | Context recall |\n|---|---|---|---|---|---|")
    for lang, s in sorted(t["by_language"].items()):
        print(f"| {lang} | {s['n']} | {s['hit@1']} | {s[f'hit@{k}']} | {s['mrr']} | {s['context_recall']} |")
    i = res["image"]
    if i.get("n"):
        print(f"\n## Image retrieval (n={i['n']}, median {i['median_ms']} ms)\n")
        print(f"Top-1 {i['top1_accuracy']}, Top-3 {i['top3_accuracy']}, mean score correct {i['mean_score_correct']}, "
              f"wrong {i['mean_score_wrong']}, suggested threshold {i['suggested_threshold']}")
    print(f"\nMisses: {len(t['misses'])} text, {len(i.get('errors', []))} image (details in docs/results/retrieval_eval.json)")


if __name__ == "__main__":
    main()
