"""Tools Claude can call. Every price, total and validation is computed here in code, never by the model."""
import copy
import random
import re
import string
import threading

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..kb import catalog, storage
from ..kb.models import KbProduct
from ..models import Conversation, Customer, Order
from ..rag.index import search_text
from ..services import fraud

ATTACH_KEY = "_attach"  # tool results carry file paths to send under this key; never shown to the model
DETAIL_KEY = "_detail"  # extra explanation for the breakdown view; never shown to the model
PHONE_RE = re.compile(r"^01[3-9]\d{8}$")
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def normalize_phone(raw: str) -> str:
    p = re.sub(r"\D", "", (raw or "").translate(BN_DIGITS))
    if p.startswith("880"):
        p = p[2:]
    return p


_items_schema = {
    "type": "array",
    "description": "Products to order",
    "items": {
        "type": "object",
        "properties": {
            "sku": {"type": "string", "description": "Variant SKU from the catalogue, e.g. HS-FN04-PIN"},
            "qty": {"type": "integer", "description": "Quantity, 1 or more"},
        },
        "required": ["sku", "qty"],
        "additionalProperties": False,
    },
}
_zone = {"type": "string", "description": "Delivery zone id from the system prompt"}  # enum filled per catalogue

TOOLS = [
    {
        "name": "search_knowledge",
        "description": "Search the shop knowledge base (products, delivery, payment, return and warranty policies, FAQ) when the provided context does not answer the question.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "quote_order",
        "description": "Calculate the exact price of an order (items + delivery charge, free delivery rule, advance payment). No order is created. Use before asking the customer to confirm. Pass the customer's phone when you have it: the fraud check may require an advance.",
        "input_schema": {
            "type": "object",
            "properties": {"items": _items_schema, "delivery_zone": _zone,
                           "phone": {"type": "string", "description": "Customer's mobile number, for the fraud check"}},
            "required": ["items", "delivery_zone"],
            "additionalProperties": False,
        },
    },
    {
        "name": "create_order",
        "description": "Place the order. Call ONLY after the customer has seen the quote and clearly confirmed.",
        "input_schema": {
            "type": "object",
            "properties": {
                "items": _items_schema,
                "delivery_zone": _zone,
                "customer_name": {"type": "string"},
                "phone": {"type": "string", "description": "11-digit Bangladeshi mobile number starting with 01"},
                "address": {"type": "string", "description": "Full address with area/thana and district"},
                "payment_method": {"type": "string", "enum": ["cod", "bkash", "nagad"]},
                "note": {"type": "string", "description": "Optional note from the customer"},
            },
            "required": ["items", "delivery_zone", "customer_name", "phone", "address", "payment_method"],
            "additionalProperties": False,
        },
    },
    {
        "name": "send_product_photos",
        "description": "Send real photos of a product to the customer (they arrive as pictures after your text). Use when the customer asks to see a product (chobi, pic, photo, dekhan, ছবি) or when photos would help them choose a colour or size. Pass a variant SKU for that colour/size, or a product code for the product in general.",
        "input_schema": {
            "type": "object",
            "properties": {
                "sku": {"type": "string", "description": "Variant SKU (e.g. HS-FN04-PIN) or product code (e.g. HS-FN04)"},
                "max_photos": {"type": "integer", "description": "How many photos, 1-5 (default 3)"},
            },
            "required": ["sku"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_my_orders",
        "description": "List this customer's orders with status (pending, confirmed, shipped, delivered, cancelled).",
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    },
    {
        "name": "cancel_order",
        "description": "Cancel one of this customer's orders that has not been shipped yet. Ask the customer to confirm first.",
        "input_schema": {
            "type": "object",
            "properties": {"order_code": {"type": "string"}},
            "required": ["order_code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "save_customer_info",
        "description": "Save customer details for the profile. Pass only fields the customer gave.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "phone": {"type": "string"},
                "address": {"type": "string"},
                "district": {"type": "string"},
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "handover_to_human",
        "description": "Pass the conversation to a human team member. The bot stops replying in this conversation.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Short reason for the human agent"}},
            "required": ["reason"],
            "additionalProperties": False,
        },
    },
]
for _t in TOOLS:
    _t["strict"] = True

_spec_cache: dict = {"v": None}
_spec_lock = threading.Lock()


def zone_ids(db: Session) -> dict[str, dict]:
    return {catalog.zone_id(z["zone"]): z for z in catalog.delivery_zones(db)}


def tool_specs() -> list[dict]:
    """TOOLS with the delivery-zone enum taken from the Delivery section (cached per catalogue version)."""
    from ..db import SessionLocal
    v = catalog.version()
    with _spec_lock:
        if _spec_cache["v"] != v:
            with SessionLocal() as db:
                ids = list(zone_ids(db)) or ["none"]
            specs = copy.deepcopy(TOOLS)
            for t in specs:
                props = t["input_schema"]["properties"]
                if "delivery_zone" in props:
                    props["delivery_zone"]["enum"] = ids
            _spec_cache.update(v=v, specs=specs)
        return _spec_cache["specs"]


class ToolError(Exception):
    pass


def _resolve(db: Session, sku: str) -> tuple:
    found = catalog.find_variant(db, sku)
    if found:
        return found
    p = catalog.find_product(db, sku)  # a product code: fine if it has only one variant
    if p:
        vs = [v for v in p.data.get("variants") or [] if v.get("active", True)]
        if len(vs) == 1:
            return p, vs[0]
        raise ToolError(f"{p.data.get('name')} has variants; ask which one: "
                        + "; ".join(f"{v['sku']} = {catalog.variant_label(v)}" for v in vs))
    valid = ", ".join(v["sku"] for p in catalog.products(db) for v in p.data.get("variants") or [] if v.get("active", True))
    raise ToolError(f"Unknown SKU {sku}. Valid variant SKUs: {valid}.")


def _quote(db: Session, items: list[dict], zone: str, phone: str | None = None) -> dict:
    if not items:
        raise ToolError("No items given.")
    zones = zone_ids(db)
    if zone not in zones:
        raise ToolError(f"Unknown delivery_zone {zone}. Valid: {', '.join(zones) or 'none (hand over to a human)'}.")
    z = zones[zone]
    lines, subtotal, extra = [], 0, 0
    for it in items:
        p, v = _resolve(db, it["sku"])
        qty = int(it["qty"])
        if qty < 1:
            raise ToolError("Quantity must be at least 1.")
        stock = v.get("stock")
        if stock is not None and qty > stock:
            pre = p.data.get("preorder")
            raise ToolError(f"Only {stock} pcs of {p.data.get('name')} ({catalog.variant_label(v)}) in stock."
                            + (f" Pre-order is possible ({p.data.get('preorder_days') or 'ask a human for the date'})."
                               if pre else ""))
        if not v.get("price"):
            raise ToolError(f"No price set for {v['sku']}; hand over to a human.")
        price = int(v["price"])
        lines.append({"sku": v["sku"], "product_code": p.code, "name": p.data.get("name"),
                      "variant": catalog.variant_label(v), "qty": qty, "unit_price": price})
        subtotal += price * qty
        extra += int(p.data.get("extra_delivery_charge") or 0) * qty
    free_from = catalog.sections(db).get("delivery", {}).get("free_delivery_from")
    delivery = 0 if free_from and subtotal >= float(free_from) else int(z["charge"]) + extra
    total = subtotal + delivery
    first = next(iter(zones)) == zone
    report = fraud.check(db, phone) if phone and PHONE_RE.match(phone) else {"reported": False, "reasons": []}
    advance, terms = catalog.advance_for(db, z, total, delivery, first, report["reported"])
    return {
        "items": lines,
        "subtotal": subtotal,
        "delivery_charge": delivery,
        "total": total,
        "delivery_zone": zone,
        "delivery_days": z.get("days"),
        "advance_needed": advance,
        "payment_terms": terms,
        DETAIL_KEY: {"fraud_check": report} if phone else {},
    }


# Best photos first when sending to a customer; screenshots and "other" only as a last resort.
PHOTO_ORDER = ["front", "side", "in-hand", "worn", "back", "top", "detail", "lifestyle", "box-contents",
               "packaging", "size-chart", "other", "screenshot"]


def _sendable(m) -> bool:
    if m.kind != "image" or m.status not in ("ready", "needs_attention"):
        return False
    ai = (m.checks or {}).get("ai") or {}
    if ai.get("matches_product") == "no" or ai.get("quality") == "poor":
        return False
    return storage.abs_path(m.path).is_file()


def _rank(m) -> tuple:
    lab = m.label or "other"
    return (PHOTO_ORDER.index(lab) if lab in PHOTO_ORDER else len(PHOTO_ORDER), m.id)


def pick_photos(db: Session, ref: str, n: int = 3) -> tuple[KbProduct, dict | None, list, dict]:
    """Photos for a variant SKU (its own photos first, then shared ones) or a product code
    (shared photos first, then one per variant)."""
    found = catalog.find_variant(db, ref)
    p, v = found if found else (catalog.find_product(db, ref), None)
    if not p:
        codes = ", ".join(x.code for x in catalog.products(db))
        raise ToolError(f"Unknown SKU or product code {ref}. Product codes: {codes}.")
    n = max(1, min(int(n or 3), 5))
    allm = [m for m in catalog.media_for(db, p.id) if m.kind == "image"]
    imgs = sorted((m for m in allm if _sendable(m)), key=_rank)
    skipped = [{"file": m.path.rsplit("/", 1)[-1], "label": m.label, "status": m.status,
                "why": _why_not(m)} for m in allm if not _sendable(m)]
    shared = [m for m in imgs if not m.variant_id]
    if v:
        order = [m for m in imgs if m.variant_id == v.get("id")] + shared
    else:
        firsts, seen = [], set()
        for m in imgs:
            if m.variant_id and m.variant_id not in seen:
                seen.add(m.variant_id)
                firsts.append(m)
        order = shared + firsts + [m for m in imgs if m not in shared and m not in firsts]
    detail = {
        "asked_for": ref, "product": p.code, "variant": catalog.variant_label(v) if v else "any (product code given)",
        "rule": ("Variant SKU: that variant's own photos first, then photos shared by all variants. "
                 if v else "Product code: shared photos first, then the best photo of each variant. ")
                + "Within each group: front, side, in-hand, worn, back... (screenshots last). "
                "Photos flagged by the upload check as wrong product or poor quality are skipped.",
        "candidates": [{"file": m.path.rsplit("/", 1)[-1], "label": m.label or "other",
                        "for": "all variants" if not m.variant_id else m.variant_id, "chosen": m in order[:n]}
                       for m in order],
        "skipped": skipped, "max": n,
    }
    return p, v, order[:n], detail


def _why_not(m) -> str:
    if m.status not in ("ready", "needs_attention"):
        return f"still {m.status}"
    ai = (m.checks or {}).get("ai") or {}
    if ai.get("matches_product") == "no":
        return "upload check: not this product"
    if ai.get("quality") == "poor":
        return "upload check: poor quality"
    return "file missing on disk"


def _order_code(db: Session) -> str:
    while True:
        code = "HS" + "".join(random.choices(string.digits, k=6))
        if not db.scalar(select(Order).where(Order.code == code)):
            return code


def run_tool(name: str, args: dict, db: Session, conv: Conversation) -> dict:
    """Executes a tool. Returns a JSON-able dict. Raises ToolError for problems Claude should fix."""
    cust: Customer = conv.customer
    if name == "search_knowledge":
        return {"results": [{"id": h["id"], "text": h["text"]} for h in search_text(args["query"], 4)]}

    if name == "quote_order":
        return _quote(db, args["items"], args["delivery_zone"], normalize_phone(args.get("phone") or "") or None)

    if name == "create_order":
        phone = normalize_phone(args["phone"])
        if not PHONE_RE.match(phone):
            raise ToolError(f"Phone '{args['phone']}' is not a valid 11-digit Bangladeshi mobile number. Ask again.")
        if len(args["address"].strip()) < 10:
            raise ToolError("Address is too short. Ask for house/road, area/thana and district.")
        q = _quote(db, args["items"], args["delivery_zone"], phone)
        note = args.get("note")
        if q["advance_needed"]:
            note = " | ".join(x for x in (note, f"Advance needed: {q['advance_needed']} Tk before dispatch") if x)
        order = Order(
            code=_order_code(db), customer_id=cust.id, items=q["items"], subtotal=q["subtotal"],
            delivery_charge=q["delivery_charge"], total=q["total"], delivery_zone=q["delivery_zone"],
            customer_name=args["customer_name"].strip(), phone=phone, address=args["address"].strip(),
            payment_method=args.get("payment_method", "cod"), note=note, status="pending",
        )
        for it in q["items"]:
            catalog.adjust_stock(db, it["sku"], -it["qty"])
        cust.name = cust.name or order.customer_name
        cust.phone, cust.address = phone, order.address
        db.add(order)
        db.flush()
        return {"order_code": order.code, "total": order.total, "status": order.status,
                "advance_needed": q["advance_needed"], "payment_terms": q["payment_terms"], DETAIL_KEY: q[DETAIL_KEY]}

    if name == "send_product_photos":
        p, v, photos, detail = pick_photos(db, args["sku"], args.get("max_photos") or 3)
        if not photos:
            raise ToolError(f"No photos uploaded yet for {p.data.get('name')}. Tell the customer you will "
                            "share photos soon, or hand over to a human if they insist.")
        variants = {x.get("id"): catalog.variant_label(x) for x in p.data.get("variants") or []}
        return {
            "sent": len(photos),
            "product": p.data.get("name"),
            "variant": catalog.variant_label(v) if v else None,
            "photos": [{"label": m.label, "variant": variants.get(m.variant_id, "all variants")} for m in photos],
            "note": "The photos are delivered after your text message. Do not paste links.",
            ATTACH_KEY: [m.path for m in photos],
            DETAIL_KEY: detail,
        }

    if name == "get_my_orders":
        orders = db.scalars(select(Order).where(Order.customer_id == cust.id).order_by(Order.id.desc()).limit(5)).all()
        return {"orders": [{
            "code": o.code, "status": o.status, "total": o.total, "created": o.created_at.strftime("%d %b %Y"),
            "items": [f"{i['qty']} x {i['name']} ({i.get('variant') or i.get('color')})" for i in o.items],
        } for o in orders]}

    if name == "cancel_order":
        o = db.scalar(select(Order).where(Order.code == args["order_code"].upper(), Order.customer_id == cust.id))
        if not o:
            raise ToolError("No order with that code for this customer.")
        if o.status not in ("pending", "confirmed"):
            raise ToolError(f"Order is already {o.status}; it can't be cancelled here. Hand over to a human.")
        o.status = "cancelled"
        for it in o.items:
            catalog.adjust_stock(db, it["sku"], it["qty"])
        return {"order_code": o.code, "status": "cancelled"}

    if name == "save_customer_info":
        if args.get("phone"):
            ph = normalize_phone(args["phone"])
            if not PHONE_RE.match(ph):
                raise ToolError("Not a valid Bangladeshi mobile number; ask the customer again.")
            cust.phone = ph
        for f in ("name", "address", "district"):
            if args.get(f):
                setattr(cust, f, args[f].strip())
        return {"saved": True}

    if name == "handover_to_human":
        conv.mode, conv.status, conv.handover_reason = "human", "needs_human", args["reason"]
        return {"handed_over": True}

    raise ToolError(f"Unknown tool {name}")
