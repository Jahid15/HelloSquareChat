"""Tools Claude can call. Every price, total and validation is computed here in code, never by the model."""
import random
import re
import string

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Conversation, Customer, Order, Product
from ..rag.index import search_text

PHONE_RE = re.compile(r"^01[3-9]\d{8}$")
DELIVERY = {"dhaka": 70, "dhaka_sub": 100, "outside": 130}
FREE_DELIVERY_FROM = 3000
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
            "sku": {"type": "string", "description": "Product SKU, e.g. GG-EB01"},
            "color": {"type": "string", "description": "One of the product's colors"},
            "qty": {"type": "integer", "description": "Quantity, 1 or more"},
        },
        "required": ["sku", "color", "qty"],
        "additionalProperties": False,
    },
}
_zone = {
    "type": "string",
    "enum": ["dhaka", "dhaka_sub", "outside"],
    "description": "dhaka = Dhaka city; dhaka_sub = Savar, Gazipur, Narayanganj, Keraniganj, Tongi; outside = any other district",
}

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
        "description": "Calculate the exact price of an order (items + delivery charge, free delivery rule). No order is created. Use before asking the customer to confirm.",
        "input_schema": {
            "type": "object",
            "properties": {"items": _items_schema, "delivery_zone": _zone},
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


class ToolError(Exception):
    pass


def _quote(db: Session, items: list[dict], zone: str) -> dict:
    if not items:
        raise ToolError("No items given.")
    if zone not in DELIVERY:
        raise ToolError(f"Unknown delivery_zone {zone}.")
    lines, subtotal = [], 0
    for it in items:
        p = db.scalar(select(Product).where(Product.sku == it["sku"].upper()))
        if not p:
            raise ToolError(f"Unknown SKU {it['sku']}. Valid: GG-EB01, GG-SW02, GG-PB03, GG-FN04, GG-SP05.")
        qty = int(it["qty"])
        if qty < 1:
            raise ToolError("Quantity must be at least 1.")
        if qty > p.stock:
            raise ToolError(f"Only {p.stock} pcs of {p.name} in stock.")
        color = next((c for c in p.colors if c.lower() == str(it["color"]).lower()), None)
        if not color:
            raise ToolError(f"{p.name} comes in: {', '.join(p.colors)}.")
        lines.append({"sku": p.sku, "name": p.name, "color": color, "qty": qty, "unit_price": p.price})
        subtotal += p.price * qty
    delivery = 0 if subtotal >= FREE_DELIVERY_FROM else DELIVERY[zone]
    return {
        "items": lines,
        "subtotal": subtotal,
        "delivery_charge": delivery,
        "total": subtotal + delivery,
        "delivery_zone": zone,
        "advance_needed": 0 if zone == "dhaka" else delivery,
        "payment_terms": "Full cash on delivery." if zone == "dhaka" or delivery == 0
        else f"Pay the {delivery} Tk delivery charge in advance by bKash/Nagad (01700-000000), rest cash on delivery.",
    }


def _order_code(db: Session) -> str:
    while True:
        code = "GG" + "".join(random.choices(string.digits, k=6))
        if not db.scalar(select(Order).where(Order.code == code)):
            return code


def run_tool(name: str, args: dict, db: Session, conv: Conversation) -> dict:
    """Executes a tool. Returns a JSON-able dict. Raises ToolError for problems Claude should fix."""
    cust: Customer = conv.customer
    if name == "search_knowledge":
        return {"results": [{"id": h["id"], "text": h["text"]} for h in search_text(args["query"], 4)]}

    if name == "quote_order":
        return _quote(db, args["items"], args["delivery_zone"])

    if name == "create_order":
        phone = normalize_phone(args["phone"])
        if not PHONE_RE.match(phone):
            raise ToolError(f"Phone '{args['phone']}' is not a valid 11-digit Bangladeshi mobile number. Ask again.")
        if len(args["address"].strip()) < 10:
            raise ToolError("Address is too short. Ask for house/road, area/thana and district.")
        q = _quote(db, args["items"], args["delivery_zone"])
        order = Order(
            code=_order_code(db), customer_id=cust.id, items=q["items"], subtotal=q["subtotal"],
            delivery_charge=q["delivery_charge"], total=q["total"], delivery_zone=q["delivery_zone"],
            customer_name=args["customer_name"].strip(), phone=phone, address=args["address"].strip(),
            payment_method=args.get("payment_method", "cod"), note=args.get("note"), status="pending",
        )
        for it in q["items"]:
            p = db.scalar(select(Product).where(Product.sku == it["sku"]))
            p.stock -= it["qty"]
        cust.name = cust.name or order.customer_name
        cust.phone, cust.address = phone, order.address
        db.add(order)
        db.flush()
        return {"order_code": order.code, "total": order.total, "status": order.status, "payment_terms": q["payment_terms"]}

    if name == "get_my_orders":
        orders = db.scalars(select(Order).where(Order.customer_id == cust.id).order_by(Order.id.desc()).limit(5)).all()
        return {"orders": [{
            "code": o.code, "status": o.status, "total": o.total, "created": o.created_at.strftime("%d %b %Y"),
            "items": [f"{i['qty']} x {i['name']} ({i['color']})" for i in o.items],
        } for o in orders]}

    if name == "cancel_order":
        o = db.scalar(select(Order).where(Order.code == args["order_code"].upper(), Order.customer_id == cust.id))
        if not o:
            raise ToolError("No order with that code for this customer.")
        if o.status not in ("pending", "confirmed"):
            raise ToolError(f"Order is already {o.status}; it can't be cancelled here. Hand over to a human.")
        o.status = "cancelled"
        for it in o.items:
            p = db.scalar(select(Product).where(Product.sku == it["sku"]))
            if p:
                p.stock += it["qty"]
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
