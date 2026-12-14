"""First run: import the demo shop (data/shop/*.json|md + placeholder photos) into the knowledge base.

Runs only when the knowledge base is empty, so edits made in the dashboard are never overwritten.
Some fields are left empty on purpose (refund details, pre-order rules...) so the checklist and the
advisor have real gaps to show in the demo.
"""
import json
import logging
import re
import shutil
from pathlib import Path

from sqlalchemy import func, select

from ..config import get_settings
from ..db import SessionLocal
from . import storage
from .catalog import bump_version, make_variants
from .models import KbMedia, KbProduct, KbSection

log = logging.getLogger(__name__)

DEMO_SECTIONS = {
    "shop": {
        "name": "HelloSquareChat", "name_bn": "হ্যালোস্কয়ার চ্যাট",
        "tagline": "Original gadgets, cash on delivery all over Bangladesh",
        "about": "Imaginary demo shop for an academic project. Sells everyday gadgets (earbuds, smart watches, "
                 "power banks, fans, speakers) through Facebook and WhatsApp.",
        "categories": ["Audio", "Wearable", "Power", "Home"],
        "facebook_page": "fb.com/hellosquarechat (demo)", "whatsapp": "01700-000000", "hotline": "01700-000000",
        "physical_store": True,
        "address": "Shop 42, Level 3, Eastern Plaza, Hatirpool, Dhaka (demo address)",
        "business_hours": "Every day 10:00 AM - 10:00 PM (Friday 3:00 PM - 10:00 PM)",
        "authenticity_claim": "All products are original brand products",
    },
    "delivery": {
        "zones": [
            {"zone": "Inside Dhaka", "areas": "Dhaka city", "charge": 70, "days": "1-2", "cod": True},
            {"zone": "Dhaka sub-areas", "areas": "Savar, Gazipur, Narayanganj, Keraniganj, Tongi", "charge": 100,
             "days": "2-3", "cod": True},
            {"zone": "Outside Dhaka", "areas": "All other districts", "charge": 130, "days": "2-4", "cod": True},
        ],
        "free_delivery_from": 3000, "couriers": ["Steadfast", "Pathao"],
        "dispatch_cutoff": "Orders confirmed before 5 PM are usually dispatched the same day",
        "tracking": True,
        "failed_delivery": "If the customer refuses the parcel without a reason, the next order needs full advance.",
    },
    "payment": {
        "methods": ["Cash on delivery", "bKash", "Nagad"],
        "bkash_number": "01700-000000", "bkash_type": "Personal (Send Money)", "nagad_number": "01700-000000",
        "advance_rule": "Delivery charge in advance outside Dhaka",
        "proof_required": ["Last 4 digits of sender number", "Transaction ID"],
    },
    "order_process": {
        "required_info": ["Full name", "Mobile number", "Full address", "District"],
        "confirmation_method": "Messenger / WhatsApp message",
        "invoice": True,
    },
    "returns": {
        "open_box_check": True, "return_window_days": 7,
        "accepted_reasons": ["Damaged on arrival", "Wrong product / colour / size", "Manufacturing fault within window",
                             "Change of mind"],
        "change_of_mind": "Accepted, customer pays delivery both ways",
        "conditions": "Box and accessories kept. Change of mind: within 3 days, unused, with the box. No refund or "
                      "replacement for physical damage, water damage beyond the rating, or a broken seal/sticker.",
        "how_to_request": "Message us with the order code and a photo of the problem.",
    },
    "refunds": {"refund_methods": ["bKash", "Nagad"]},
    "cancellation": {"before_dispatch": "Free"},
    "warranty": {
        "type": "Repair / service",
        "claim_process": "Send the product to our Hatirpool shop or by courier, with the order number or the phone "
                         "number used to order.",
        "service_location": "Hatirpool shop, or courier to us", "courier_cost": "Customer one way, shop return",
        "voids_warranty": "Physical damage, water damage beyond the rating, broken seal",
    },
    "offers": {"negotiation": "Fixed price, no bargaining"},
    "wholesale": {"available": True, "min_qty": 10, "terms": "Wholesale prices for 10+ pieces of one product. "
                                                              "A human sales agent handles wholesale."},
    "support": {
        "tone": "Friendly and respectful (apni)", "human_hours": "10 AM - 10 PM", "disclose_ai": True,
        "handover_topics": ["Complaints", "Returns and refunds", "Wholesale", "Bargaining", "Angry customer"],
    },
}


def _faq_items(shop_dir: Path) -> list[dict]:
    path = shop_dir / "faq.md"
    if not path.exists():
        return []
    parts = re.split(r"^## +", path.read_text(encoding="utf-8"), flags=re.M)[1:]
    out = []
    for part in parts:
        q, _, a = part.partition("\n")
        out.append({"q": q.strip(), "a": a.strip()})
    return out


def import_shop(db, shop_dir: Path, sections: dict) -> None:
    """Writes a shop into an EMPTY knowledge base: policy sections, FAQ (faq.md), products
    (products.json) and their photos/videos (media/<CODE>/, shared by every variant).
    The media worker checks the files afterwards; then the vector database can be built."""
    s = get_settings()
    src = shop_dir / "products.json"
    shop = json.loads(src.read_text(encoding="utf-8")) if src.exists() else {"products": []}
    for key, data in sections.items():
        db.add(KbSection(key=key, data=data))
    db.add(KbSection(key="faq", data={"items": _faq_items(shop_dir)}))

    for i, p in enumerate(shop["products"]):
        colors = p.get("colors") or []
        options = [{"name": "Color", "values": colors}] if colors else []
        variants = make_variants(p["sku"], options, [])
        per = (p.get("stock", 0) // max(len(variants), 1))
        for v in variants:
            v.update(price=p["price"], regular_price=p.get("regular_price"), stock=per)
        specs = p.get("specs") or {}
        specs = specs if isinstance(specs, list) else [{"label": k, "value": v} for k, v in specs.items()]
        data = {
            "name": p["name"], "name_bn": p.get("name_bn"), "status": "active", "category": p.get("category"),
            "grade": p.get("grade", "Imported non-brand"),
            "short_description": p.get("short_description") or p.get("description", "").split(". ")[0] + ".",
            "description": p.get("description", "") + (" Looks like: " + p["visual_description"]
                                                       if p.get("visual_description") else ""),
            "aliases": p.get("aliases") or [], "specs": specs, "warranty": p.get("warranty"),
            "returnable": p.get("returnable", True), "options": options, "variants": variants,
        }
        for k in ("brand", "model", "in_box", "usage", "weight_kg", "extra_delivery_charge", "custom_fields", "notes"):
            if p.get(k) not in (None, "", []):
                data[k] = p[k]
        row = KbProduct(code=p["sku"], data=data, sort=i)
        db.add(row)
        db.flush()
        folder = shop_dir / "media" / p["sku"]
        files = sorted(f for f in folder.iterdir() if storage.kind_for(f.name) in ("image", "video")) \
            if folder.exists() else []
        for f in files:
            kind = storage.kind_for(f.name)
            dest = storage.dest_path(row, None, kind, f.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            db.add(KbMedia(product_id=row.id, variant_id=None, kind=kind, original_name=f.name,
                           path=storage.rel(dest), sha256=storage.sha256_file(dest), size=dest.stat().st_size,
                           status="queued", stage="waiting",
                           checks={"demo_placeholder": True} if f.name.startswith("placeholder_") else {}))
    bump_version(db)


def seed_kb() -> bool:
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(KbProduct)) or db.scalar(select(func.count()).select_from(KbSection)):
            return False
        import_shop(db, get_settings().data_dir / "shop", DEMO_SECTIONS)
        db.commit()
    log.info("knowledge base seeded from the demo shop")
    return True
