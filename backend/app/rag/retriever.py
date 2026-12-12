"""Multimodal retrieval: combines image similarity, text similarity and keyword (alias) matches
into one context block for the LLM."""
import time
from dataclasses import asdict, dataclass, field

from PIL import Image

from ..config import get_settings
from .index import ImageMatch, search_image, search_text
from .knowledge import alias_matches, chunk, section_matches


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


def retrieve(text: str | None, image: Image.Image | None) -> Retrieval:
    s = get_settings()
    t0 = time.perf_counter()
    r = Retrieval()
    if image is not None:
        r.image_matches = search_image(image)
        if r.image_matches and r.image_matches[0].score >= s.image_match_threshold:
            r.confident_sku = r.image_matches[0].sku

    query = (text or "").strip()
    hits: dict[str, dict] = {}
    if query:
        for h in search_text(query, s.text_top_k):
            hits[h["id"]] = h
    # Always include the product chunk for keyword hits and for the image match.
    wanted = set(alias_matches(query)) if query else set()
    if r.image_matches:
        wanted.add(r.confident_sku or r.image_matches[0].sku)
    ids = [f"product-{sku}" for sku in wanted] + (section_matches(query) if query else [])
    for cid in ids:
        c = chunk(cid)
        if c:
            hits.setdefault(c["id"], {**c, "score": None})
    r.text_hits = list(hits.values())
    r.ms = int((time.perf_counter() - t0) * 1000)
    return r
