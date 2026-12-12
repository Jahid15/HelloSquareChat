"""Turns the shop data (products.json, policies.md, faq.md) into text chunks for retrieval."""
import json
import re
from functools import lru_cache
from pathlib import Path

from ..config import get_settings

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def shop_dir() -> Path:
    return get_settings().data_dir / "shop"


@lru_cache
def load_shop() -> dict:
    return json.loads((shop_dir() / "products.json").read_text(encoding="utf-8"))


def product_text(p: dict) -> str:
    specs = "; ".join(f"{k}: {v}" for k, v in p.get("specs", {}).items())
    return (
        f"Product {p['sku']}: {p['name']} ({p.get('name_bn', '')}). Category: {p.get('category', '')}. "
        f"Price: {p['price']} Taka (regular {p.get('regular_price', p['price'])} Taka). "
        f"Colors: {', '.join(p.get('colors', []))}. Stock: {p.get('stock', 0)} pcs. "
        f"Warranty: {p.get('warranty', 'none')}. Also called: {', '.join(p.get('aliases', []))}. "
        f"{p.get('description', '')} Looks like: {p.get('visual_description', '')} Specs: {specs}."
    )


def _markdown_sections(path: Path, source: str) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^## +", text, flags=re.M)[1:]
    chunks = []
    for i, part in enumerate(parts):
        title, _, body = part.partition("\n")
        chunks.append({
            "id": f"{source}-{i}",
            "source": source,
            "title": title.strip(),
            "text": f"{title.strip()}\n{body.strip()}",
        })
    return chunks


def build_chunks() -> list[dict]:
    shop = load_shop()
    chunks = [{
        "id": f"product-{p['sku']}",
        "source": "product",
        "sku": p["sku"],
        "title": p["name"],
        "text": product_text(p),
    } for p in shop["products"]]
    s = shop["shop"]
    chunks.append({
        "id": "shop-info",
        "source": "shop",
        "title": "Shop information",
        "text": f"{s['name']} ({s['name_bn']}). {s['tagline']}. Phone {s['phone']}. Address: {s['address']}. "
                f"Hours: {s['business_hours']}.",
    })
    chunks += _markdown_sections(shop_dir() / "policies.md", "policy")
    chunks += _markdown_sections(shop_dir() / "faq.md", "faq")
    return chunks


def product_media(sku: str) -> tuple[list[Path], list[Path]]:
    """Images and videos for one product: data/shop/media/<SKU>/ (+ extracted frames)."""
    images, videos = [], []
    for folder in (shop_dir() / "media" / sku, shop_dir() / "frames" / sku):
        if not folder.exists():
            continue
        for f in sorted(folder.iterdir()):
            ext = f.suffix.lower()
            if ext in IMAGE_EXT:
                images.append(f)
            elif ext in VIDEO_EXT:
                videos.append(f)
    return images, videos


def alias_matches(text: str) -> list[str]:
    """SKUs whose name or alias appears in the text (helps Banglish and Bangla queries)."""
    t = text.lower()
    hits = []
    for p in load_shop()["products"]:
        words = [p["name"].lower(), p.get("name_bn", "")] + [a.lower() for a in p.get("aliases", [])]
        if any(w and w in t for w in words):
            hits.append(p["sku"])
    return hits
