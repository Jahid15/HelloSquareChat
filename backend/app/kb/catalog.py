"""Read access to the knowledge base for the bot, the tools and the index builder."""
import itertools
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..db import SessionLocal
from .models import KbMedia, KbMeta, KbProduct, KbSection
from .schema import COMMON_FIELDS, PRODUCT_FIELDS, SECTIONS, section

BN = re.compile(r"[ঀ-৿]")


# ---------------- version (prompt cache key; bumped on every edit) ----------------

def bump_version(db: Session) -> int:
    m = db.get(KbMeta, "version") or KbMeta(key="version", value={"n": 0})
    m.value = {"n": int(m.value.get("n", 0)) + 1}
    db.merge(m)
    return m.value["n"]


def version() -> int:
    with SessionLocal() as db:
        m = db.get(KbMeta, "version")
        return int(m.value.get("n", 0)) if m else 0


def get_meta(db: Session, key: str) -> dict:
    m = db.get(KbMeta, key)
    return dict(m.value) if m else {}


def set_meta(db: Session, key: str, value: dict) -> None:
    db.merge(KbMeta(key=key, value=value))


# ---------------- reads ----------------

def sections(db: Session) -> dict[str, dict]:
    return {s.key: s.data or {} for s in db.scalars(select(KbSection))}


def section_rows(db: Session) -> dict[str, KbSection]:
    return {s.key: s for s in db.scalars(select(KbSection))}


def products(db: Session, active_only: bool = True) -> list[KbProduct]:
    rows = db.scalars(select(KbProduct).order_by(KbProduct.sort, KbProduct.id)).all()
    return [p for p in rows if not active_only or p.data.get("status") == "active"]


def media_for(db: Session, product_id: int) -> list[KbMedia]:
    return db.scalars(select(KbMedia).where(KbMedia.product_id == product_id).order_by(KbMedia.id)).all()


def find_variant(db: Session, sku: str) -> tuple[KbProduct, dict] | None:
    sku = (sku or "").strip().upper()
    for p in products(db):
        for v in p.data.get("variants") or []:
            if v.get("active", True) and v.get("sku", "").upper() == sku:
                return p, v
    return None


def variant_label(v: dict) -> str:
    return ", ".join(f"{k}: {val}" for k, val in (v.get("options") or {}).items()) or "standard"


def new_variant_id() -> str:
    return uuid.uuid4().hex[:8]


def make_variants(code: str, options: list[dict], old: list[dict]) -> list[dict]:
    """All option combinations. Keeps price/stock/id of variants that already existed."""
    dims = [(d["name"], d.get("values") or []) for d in options if d.get("name") and d.get("values")]
    by_key = {tuple(sorted((v.get("options") or {}).items())): v for v in old}
    if not dims:
        if old:
            return old
        return [{"id": new_variant_id(), "sku": code, "options": {}, "price": None, "regular_price": None,
                 "stock": None, "active": True}]
    out = []
    for combo in itertools.product(*[vals for _, vals in dims]):
        opts = {name: val for (name, _), val in zip(dims, combo)}
        key = tuple(sorted(opts.items()))
        if key in by_key:
            out.append(by_key[key])
            continue
        suffix = "-".join(re.sub(r"[^A-Z0-9]", "", str(v).upper())[:3] or "X" for v in combo)
        base = old[0] if old else {}
        out.append({"id": new_variant_id(), "sku": f"{code}-{suffix}", "options": opts,
                    "price": base.get("price"), "regular_price": base.get("regular_price"),
                    "stock": None, "active": True})
    return out


# ---------------- delivery & payment rules (used by order tools) ----------------

def delivery_zones(db: Session) -> list[dict]:
    zones = sections(db).get("delivery", {}).get("zones") or []
    return [z for z in zones if str(z.get("zone", "")).strip() and z.get("charge") not in (None, "")]


def zone_id(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def advance_for(db: Session, zone: dict, total: int, delivery_charge: int, is_first_zone: bool,
                reported: bool = False) -> tuple[int, str]:
    """(advance amount, human-readable payment terms) from the Payment section.
    reported: the fraud check found a report on the customer's number."""
    pay = sections(db).get("payment", {})
    rule = pay.get("advance_rule") or "No advance, full cash on delivery"
    numbers = ", ".join(f"{m} {pay.get(k)}" for m, k in (("bKash", "bkash_number"), ("Nagad", "nagad_number"),
                                                          ("Rocket", "rocket_number")) if pay.get(k))
    if pay.get("bkash_number") and (pay.get("bkash_type") or "").startswith("Merchant"):
        numbers = numbers.replace(f"bKash {pay['bkash_number']}",
                                  f"bKash merchant {pay['bkash_number']}, use the Payment option, no extra charge")
    if reported and pay.get("fraud_check"):
        full = (pay.get("reported_advance") or "Full payment in advance").startswith("Full")
        adv = total if full else delivery_charge
        rest = total - adv
        return adv, (f"This number has an earlier delivery report, so {adv} Tk must be paid in advance "
                     f"({numbers or 'bKash/Nagad'}) before dispatch"
                     + (f", the remaining {rest} Tk cash on delivery." if rest > 0 else ", nothing to pay on delivery."))
    adv = 0
    if rule.startswith("Delivery charge in advance outside"):
        adv = 0 if is_first_zone else delivery_charge
    elif rule.startswith("Delivery charge in advance for all"):
        adv = delivery_charge
    elif rule.startswith("Percentage"):
        adv = round(total * float(pay.get("advance_percent") or 0) / 100)
    elif rule.startswith("Full payment"):
        adv = total
    above = pay.get("advance_above")
    if above and total >= float(above) and adv == 0:
        adv = delivery_charge or round(total * 0.1)
    if not zone.get("cod", True):
        adv = total
    if adv <= 0:
        return 0, "Full cash on delivery."
    rest = total - adv
    return adv, (f"Pay {adv} Tk in advance ({numbers or 'bKash/Nagad'})"
                 + (f", the remaining {rest} Tk cash on delivery." if rest > 0 else ", nothing to pay on delivery."))


# ---------------- text for the vector database ----------------

def _fmt(fd: dict, v) -> str | None:
    t = fd["type"]
    if v in (None, "", [], {}):
        return None
    if t == "bool":
        return "Yes" if v else "No"
    if t in ("money",):
        return f"{v} Taka"
    if t in ("multiselect", "tags"):
        return ", ".join(map(str, v))
    if t == "keyvalue":
        return "; ".join(f"{r.get('label')}: {r.get('value')}" for r in v if r.get("label"))
    if t == "table":
        rows = []
        for r in v:
            rows.append(" | ".join(f"{c['label']}: {_fmt({'type': c['type']}, r.get(c['key'])) or '-'}" for c in fd["columns"]))
        return "\n  - " + "\n  - ".join(rows)
    if t == "qa_list":
        return None  # FAQ items become their own chunks
    return f"{v}{fd.get('unit', '') if t == 'number' else ''}"


def answers_text(answers: list[dict]) -> str:
    return "\n".join(f"Q: {a['question']}\nA: {a['answer']}" for a in answers or [] if a.get("answer"))


def section_text(key: str, data: dict, answers: list[dict] | None = None) -> str:
    s = section(key)
    lines = [f"{s['title']}:"]
    for fd in s["fields"] + COMMON_FIELDS:
        val = _fmt(fd, data.get(fd["key"]))
        if val:
            lines.append(f"- {fd['label']}: {val}")
    extra = answers_text(answers)
    if extra:
        lines.append("Owner's answers:\n" + extra)
    return "\n".join(lines)


def product_text(p: KbProduct) -> str:
    d = p.data
    vs = [v for v in d.get("variants") or [] if v.get("active", True)]
    prices = sorted({v["price"] for v in vs if v.get("price")})
    head = f"Product {p.code}: {d.get('name')}" + (f" ({d['name_bn']})" if d.get("name_bn") else "")
    if prices:
        head += f". Price {prices[0]} Taka" + (f" to {prices[-1]} Taka" if len(prices) > 1 else "")
    opts = "; ".join(f"{o['name']}: {', '.join(o.get('values') or [])}" for o in d.get("options") or [] if o.get("name"))
    lines = [head + (f". {opts}" if opts else "") + "."]
    if d.get("aliases"):
        lines.append("- Also called: " + ", ".join(d["aliases"]))
    for fd in PRODUCT_FIELDS + COMMON_FIELDS:
        if fd["key"] in ("name", "name_bn", "status", "aliases"):
            continue
        val = _fmt(fd, d.get(fd["key"]))
        if val:
            lines.append(f"- {fd['label']}: {val}")
    if vs:
        lines.append("- Variants (SKU | options | price | stock):")
        for v in vs:
            reg = f" (regular {v['regular_price']} Tk)" if v.get("regular_price") else ""
            stock = v.get("stock")
            lines.append(f"  - {v['sku']} | {variant_label(v)} | {v.get('price')} Tk{reg} | "
                         + ("out of stock" if stock == 0 else f"{stock} in stock"))
    extra = answers_text(p.answers)
    if extra:
        lines.append("Owner's answers about this product:\n" + extra)
    return "\n".join(lines)


def build_chunks(db: Session) -> list[dict]:
    chunks = []
    for p in products(db):
        d = p.data
        chunks.append({"id": f"product-{p.code}", "source": "product", "sku": p.code, "title": d.get("name"),
                       "text": product_text(p)})
        for m in media_for(db, p.id):
            if m.status in ("ready", "needs_attention") and (m.transcript_clean or m.transcript):
                variant = next((v for v in d.get("variants") or [] if v["id"] == m.variant_id), None)
                where = f" ({variant_label(variant)})" if variant else ""
                chunks.append({"id": f"media-{m.id}", "source": m.kind, "sku": p.code,
                               "title": f"{d.get('name')} {m.kind}",
                               "text": f"From a {m.kind} about {d.get('name')}{where}: {m.transcript_clean or m.transcript}"})
    rows = section_rows(db)
    for s in SECTIONS:
        row = rows.get(s["key"])
        if not row:
            continue
        if s["key"] == "faq":
            for i, it in enumerate(row.data.get("items") or []):
                if it.get("q") and it.get("a"):
                    chunks.append({"id": f"faq-{i}", "source": "faq", "title": it["q"], "text": f"{it['q']}\n{it['a']}"})
            continue
        text = section_text(s["key"], row.data, row.answers)
        if text.count("\n") >= 1:
            chunks.append({"id": f"section-{s['key']}", "source": "policy", "title": s["title"], "text": text})
    for m in db.scalars(select(KbMedia).where(KbMedia.section_key.is_not(None))):
        if m.transcript_clean or m.transcript:
            chunks.append({"id": f"media-{m.id}", "source": "document", "title": m.original_name,
                           "text": m.transcript_clean or m.transcript})
    return chunks


def alias_index(db: Session) -> list[tuple[str, list[str]]]:
    out = []
    for p in products(db):
        d = p.data
        words = [d.get("name", ""), d.get("name_bn", "")] + list(d.get("aliases") or [])
        out.append((p.code, [w.lower() for w in words if w and len(w) >= 2]))
    return out


def find_product(db: Session, code: str) -> KbProduct | None:
    code = (code or "").strip().upper()
    return next((p for p in products(db) if p.code.upper() == code), None)


def adjust_stock(db: Session, sku: str, delta: int) -> None:
    """Change a variant's stock (orders, cancellations). Unknown stock (None) stays unknown."""
    for p in db.scalars(select(KbProduct)):
        vs = p.data.get("variants") or []
        for v in vs:
            if v.get("sku", "").upper() == (sku or "").upper():
                if v.get("stock") is not None:
                    v["stock"] = max(0, int(v["stock"]) + delta)
                    flag_modified(p, "data")
                    bump_version(db)
                return
