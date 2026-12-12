"""Multimodal retrieval: combines image similarity, text similarity and keyword (alias) matches
into one context block for the LLM."""
import time
from dataclasses import asdict, dataclass, field

from PIL import Image

from ..config import get_settings
from ..llm.trace import NullTrace, Trace
from .index import ImageMatch, search_image, search_text
from .knowledge import alias_hits, chunk, section_hits


@dataclass
class Retrieval:
    image_matches: list[ImageMatch] = field(default_factory=list)
    confident_sku: str | None = None
    text_hits: list[dict] = field(default_factory=list)
    ms: int = 0

    def to_meta(self) -> dict:
        return {
            "image_matches": [asdict(m) for m in self.image_matches],
            "confident_sku": self.confident_sku,
            "text_hits": [{"id": h["id"], "score": h.get("score")} for h in self.text_hits],
            "retrieval_ms": self.ms,
        }

    def context(self) -> str:
        lines = []
        if self.image_matches:
            lines.append("IMAGE SEARCH (customer sent a picture; cosine similarity to our product photos):")
            for m in self.image_matches:
                closest = f"; closest photo is of variant {m.variant_sku} ({m.variant})" if m.variant_sku else ""
                lines.append(f"- {m.sku} {m.name}: similarity {m.score:.2f}{closest}")
            if self.confident_sku:
                lines.append(f"=> Confident match: {self.confident_sku}. Confirm the colour/size with the customer "
                             "unless the picture clearly shows it.")
            else:
                lines.append("=> No confident match. Look at the picture yourself; if it is not one of our products, say so politely.")
        if self.text_hits:
            lines.append("KNOWLEDGE BASE (most relevant first):")
            for h in self.text_hits:
                lines.append(f"[{h['id']}] {h['text']}")
        return "\n".join(lines)


def retrieve(text: str | None, images: "list[Image.Image] | Image.Image | None", trace: Trace | None = None) -> Retrieval:
    """images: the photos of this turn (several when the customer sent a burst of messages)."""
    s = get_settings()
    tr = trace or NullTrace()
    t0 = time.perf_counter()
    r = Retrieval()
    imgs = [] if images is None else (images if isinstance(images, list) else [images])
    best: dict[str, ImageMatch] = {}
    for n, image in enumerate(imgs, 1):
        tag = f" {n}" if len(imgs) > 1 else ""
        d: dict = {}
        with tr.step("embed", f"Photo{tag} → vector", f"OpenCLIP {s.clip_model} ({s.embed_backend})") as st:
            matches = search_image(image, detail=d)
            st["data"] = {"model": f"OpenCLIP {s.clip_model} / {s.clip_pretrained}", "backend": s.embed_backend,
                          "size": f"{image.width}x{image.height}", **d.get("vector", {})}
        top = matches[0] if matches else None
        tr.add("search", f"Image search{tag} (FAISS)",
               f"{d.get('index_size', 0)} product photos compared; best {top.sku} at {top.score:.2f}" if top else "No product photos indexed",
               ms=d.get("search_ms"), nearest_photos=d.get("nearest_photos", []),
               products=[{"sku": m.sku, "name": m.name, "score": m.score, "closest_variant": m.variant} for m in matches])
        if top and top.score >= s.image_match_threshold:
            tr.add("decision", f"Confident photo match{tag}", f"{top.score:.2f} ≥ threshold {s.image_match_threshold} → it is {top.sku} ({top.name})",
                   rule="The product's details are added to the context and the AI is told to confirm colour/size.")
        else:
            tr.add("decision", f"No confident photo match{tag}",
                   f"best {top.score:.2f} < threshold {s.image_match_threshold}" if top else "nothing to compare",
                   rule="The AI is told to look at the picture itself and say politely if we don't sell it. "
                        "The closest product is still added to the context.")
        for m in matches:
            if m.sku not in best or m.score > best[m.sku].score:
                best[m.sku] = m
    if best:
        r.image_matches = sorted(best.values(), key=lambda x: -x.score)[:3]
        if r.image_matches[0].score >= s.image_match_threshold:
            r.confident_sku = r.image_matches[0].sku

    query = (text or "").strip()
    hits: dict[str, dict] = {}
    if query:
        d = {}
        with tr.step("embed", "Question → vector", f"{s.text_model.split('/')[-1]} ({s.embed_backend})") as st:
            found = search_text(query, s.text_top_k, detail=d)
            st["data"] = {"model": s.text_model, "backend": s.embed_backend, "text": query, **d.get("vector", {}),
                          "note": "Vectors are normalised, so the search score is cosine similarity (1 = same meaning)."}
        for h in found:
            hits[h["id"]] = h
        tr.add("search", "Text search (FAISS)",
               f"{d.get('index_size', 0)} passages searched → top {len(found)} chunks: " + ", ".join(f"{h['id']} {h['score']:.2f}" for h in found),
               ms=d.get("search_ms"), top_k=s.text_top_k, passages=d.get("raw", []),
               rule="Each chunk is split into short passages; a chunk scores as its best passage. Duplicates are skipped.")
    else:
        tr.add("search", "Text search skipped", "The customer sent only a picture.")

    with tr.step("search", "Keyword matches") as st:
        aliases = alias_hits(query) if query else {}
        sections = section_hits(query) if query else {}
        wanted = set(aliases)
        if r.image_matches:
            wanted.add(r.confident_sku or r.image_matches[0].sku)
        added = []
        for cid in [f"product-{sku}" for sku in wanted] + list(sections):
            c = chunk(cid)
            if c and c["id"] not in hits:
                hits[c["id"]] = {**c, "score": None}
                added.append(cid)
        st["summary"] = (f"products {', '.join(aliases) or 'none'} · policies {', '.join(k.removeprefix('section-') for k in sections) or 'none'}"
                         + (f" → added {', '.join(added)}" if added else " → nothing new to add"))
        st["data"] = {"product_words": aliases, "policy_words": sections, "added": added,
                      "rule": "Product names/aliases and policy words (e.g. 'delivery', 'ferot') always bring in their chunk, "
                              "even if the vector search missed it."}
    r.text_hits = list(hits.values())
    r.ms = int((time.perf_counter() - t0) * 1000)
    ctx = r.context()
    tr.add("decision", "Context for the AI",
           f"{len(r.text_hits)} chunks, {len(ctx):,} characters" if r.text_hits else
           "Nothing relevant found → the AI gets no extra facts; it may call search_knowledge or hand over to a human",
           chunks=[{"id": h["id"], "score": h.get("score"), "text": h["text"]} for h in r.text_hits], context=ctx)
    return r
