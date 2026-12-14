import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from starlette.concurrency import run_in_threadpool

from ..channels.meta import send_to_customer
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..kb import catalog
from ..models import ORDER_STATUSES, ApiCall, Conversation, Customer, FollowUp, FraudReport, Message, Order
from ..rag.index import indexes_ready
from ..services import fraud
from ..services.chat import Incoming, agent_reply, busy, handle_incoming

router = APIRouter(prefix="/api")


def iso(dt: datetime) -> str:
    """SQLite drops the timezone; all stored times are UTC."""
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


# ---------------- auth (one shared password; enough for a demo dashboard) ----------------

def _token() -> str:
    return hashlib.sha256(("hsc:" + get_settings().admin_password).encode()).hexdigest()


def require_admin(authorization: str = Header(default="")) -> None:
    if not get_settings().admin_login:
        return
    if authorization.removeprefix("Bearer ").strip() != _token():
        raise HTTPException(401, "login required")


class LoginIn(BaseModel):
    password: str


@router.post("/login")
def login(body: LoginIn):
    if get_settings().admin_login and body.password != get_settings().admin_password:
        raise HTTPException(401, "wrong password")
    return {"token": _token()}


@router.get("/health")
def health():
    s = get_settings()
    from ..services.chat import chat_config, load_now
    return {"ok": True, "login": s.admin_login, "indexes": indexes_ready(), "llm_mode": s.llm_mode,
            "model": chat_config().label,
            "replies": load_now()}


# ---------------- web chat (customer side, used for local testing and the website widget) ----------------

def _msg_out(m: Message) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "image": f"/media/{m.image}" if m.image else None,
            "images": [f"/media/{x}" for x in (m.meta or {}).get("images", [])],
            "meta": m.meta, "created_at": iso(m.created_at)}


def _web_handle(inc: Incoming, wait: bool = True):
    with SessionLocal() as db:
        return handle_incoming(db, inc, wait=wait)


@router.post("/chat")
async def web_chat(session_id: str = Form(...), text: str = Form(""), name: str = Form(""),
                   image: UploadFile | None = File(None), wait: bool = Form(True)):
    """wait=true: answer with the reply (scripts, load tests). wait=false: return at once; the chat
    page reads the reply from GET /api/chat/{session_id}, like a real messenger."""
    data = await image.read() if image and image.filename else None
    if data and len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "image too large (max 8 MB)")
    if not text.strip() and not data:
        raise HTTPException(400, "send text or an image")
    out = await run_in_threadpool(_web_handle, Incoming("web", session_id[:120], text.strip() or None, data, name or None), wait)
    return {"reply": out.text, "images": [f"/media/{x}" for x in out.images], "conversation_id": out.conversation_id,
            "message_id": out.customer_message_id, "answers": out.answers}


@router.get("/chat/{session_id}")
def web_chat_history(session_id: str, after: int = 0, db: Session = Depends(get_db)):
    cust = db.scalar(select(Customer).where(Customer.channel == "web", Customer.external_id == session_id))
    if not cust or not cust.conversation:
        return {"messages": []}
    msgs = [m for m in cust.conversation.messages if m.id > after and m.role != "system"]
    # Public endpoint: no internal meta (tools, retrieval, token costs) for customers.
    return {"messages": [{**_msg_out(m), "meta": {}} for m in msgs], "mode": cust.conversation.mode,
            "conversation_id": cust.conversation.id, "typing": busy(cust.conversation.id)}


# ---------------- dashboard ----------------

admin = APIRouter(prefix="/api/admin", dependencies=[Depends(require_admin)])


def _last_messages(db: Session, conv_ids: list[int]) -> dict[int, Message]:
    """Last message of each conversation in one query (avoids loading whole histories)."""
    if not conv_ids:
        return {}
    last_ids = select(func.max(Message.id)).where(Message.conversation_id.in_(conv_ids)).group_by(Message.conversation_id)
    return {m.conversation_id: m for m in db.scalars(select(Message).where(Message.id.in_(last_ids)))}


def _conv_out(c: Conversation, last: Message | None = None, use_loaded: bool = True) -> dict:
    if last is None and use_loaded:
        last = c.messages[-1] if c.messages else None
    cu = c.customer
    return {
        "id": c.id, "mode": c.mode, "status": c.status, "unread": c.unread, "handover_reason": c.handover_reason,
        "last_message_at": iso(c.last_message_at),
        "last_message": (last.text or "[photo]")[:120] if last else "",
        "customer": {"id": cu.id, "name": cu.name, "channel": cu.channel, "external_id": cu.external_id,
                     "phone": cu.phone},
    }


def conversation_usage(db: Session, cid: int) -> dict:
    """Total Claude cost and tokens of one conversation (every bot reply in it)."""
    r = db.execute(select(func.count(ApiCall.id), func.count(func.distinct(ApiCall.message_id)),
                          func.coalesce(func.sum(ApiCall.cost_usd), 0), func.coalesce(func.sum(ApiCall.input_tokens), 0),
                          func.coalesce(func.sum(ApiCall.cache_read), 0), func.coalesce(func.sum(ApiCall.cache_write), 0),
                          func.coalesce(func.sum(ApiCall.output_tokens), 0))
                   .where(ApiCall.conversation_id == cid)).one()
    return {"calls": r[0], "replies": r[1], "cost_usd": round(r[2], 6), "input": r[3], "cache_read": r[4],
            "cache_write": r[5], "output": r[6]}


@admin.get("/conversations")
def conversations(status: str | None = None, db: Session = Depends(get_db)):
    q = (select(Conversation).options(selectinload(Conversation.customer))
         .order_by(Conversation.last_message_at.desc()).limit(200))
    if status:
        q = q.where(Conversation.status == status)
    convs = db.scalars(q).all()
    last = _last_messages(db, [c.id for c in convs])
    spent = dict(db.execute(select(ApiCall.conversation_id, func.sum(ApiCall.cost_usd))
                            .where(ApiCall.conversation_id.in_([c.id for c in convs]))
                            .group_by(ApiCall.conversation_id)).all())
    return [{**_conv_out(c, last.get(c.id), use_loaded=False), "cost_usd": round(spent.get(c.id) or 0, 6)}
            for c in convs]


@admin.get("/conversations/{cid}")
def conversation(cid: int, db: Session = Depends(get_db)):
    c = db.get(Conversation, cid) or _404()
    c.unread = 0
    db.commit()
    cu = c.customer
    return {
        **_conv_out(c),
        "usage": conversation_usage(db, c.id),
        "messages": [_msg_out(m) for m in c.messages],
        "profile": {"id": cu.id, "name": cu.name, "phone": cu.phone, "address": cu.address, "district": cu.district,
                    "notes": cu.notes, "tags": cu.tags, "channel": cu.channel},
        "orders": [_order_out(o) for o in sorted(cu.orders, key=lambda o: -o.id)],
    }


class ReplyIn(BaseModel):
    text: str


@admin.post("/conversations/{cid}/reply")
async def reply(cid: int, body: ReplyIn, db: Session = Depends(get_db)):
    c = db.get(Conversation, cid) or _404()
    if not body.text.strip():
        raise HTTPException(400, "empty")
    c.mode = "human"  # an agent replying takes over the chat
    m = agent_reply(db, c, body.text.strip())
    await send_to_customer(c.customer.channel, c.customer.external_id, m.text)
    return _msg_out(m)


class ModeIn(BaseModel):
    mode: str  # ai | human
    status: str | None = None


@admin.post("/conversations/{cid}/mode")
def set_mode(cid: int, body: ModeIn, db: Session = Depends(get_db)):
    c = db.get(Conversation, cid) or _404()
    if body.mode not in ("ai", "human"):
        raise HTTPException(400, "mode must be ai or human")
    c.mode = body.mode
    if body.mode == "ai" and c.status == "needs_human":
        c.status = "open"
    if body.status in ("open", "needs_human", "closed"):
        c.status = body.status
    db.commit()
    return _conv_out(c)


class CustomerIn(BaseModel):
    name: str | None = None
    phone: str | None = None
    address: str | None = None
    district: str | None = None
    notes: str | None = None
    tags: list[str] | None = None


@admin.get("/customers")
def customers(db: Session = Depends(get_db)):
    rows = db.scalars(select(Customer).order_by(Customer.id.desc()).limit(500)).all()
    return [{"id": c.id, "name": c.name, "phone": c.phone, "channel": c.channel, "district": c.district,
             "tags": c.tags, "orders": len(c.orders), "spent": sum(o.total for o in c.orders if o.status != "cancelled"),
             "conversation_id": c.conversation.id if c.conversation else None,
             "created_at": iso(c.created_at)} for c in rows]


class FraudIn(BaseModel):
    phone: str
    reason: str | None = None


def _phone_or_400(raw: str) -> str:
    from ..llm.tools import PHONE_RE, normalize_phone
    phone = normalize_phone(raw)
    if not PHONE_RE.match(phone):
        raise HTTPException(400, "Not a valid 11-digit Bangladeshi mobile number")
    return phone


@admin.get("/fraud-reports")
def fraud_reports(db: Session = Depends(get_db)):
    rows = db.scalars(select(FraudReport).order_by(FraudReport.id.desc()).limit(1000)).all()
    return [{"id": r.id, "phone": r.phone, "reason": r.reason, "created_at": iso(r.created_at)} for r in rows]


@admin.post("/fraud-reports")
def add_fraud_report(body: FraudIn, db: Session = Depends(get_db)):
    r = FraudReport(phone=_phone_or_400(body.phone), reason=(body.reason or "").strip() or None)
    db.add(r)
    db.commit()
    return {"id": r.id, "phone": r.phone}


@admin.delete("/fraud-reports/{rid}")
def delete_fraud_report(rid: int, db: Session = Depends(get_db)):
    r = db.get(FraudReport, rid) or _404()
    db.delete(r)
    db.commit()
    return {"ok": True}


@admin.get("/fraud-check")
def fraud_check(phone: str, db: Session = Depends(get_db)):
    p = _phone_or_400(phone)
    return {"phone": p, **fraud.check(db, p)}


@admin.patch("/customers/{cid}")
def update_customer(cid: int, body: CustomerIn, db: Session = Depends(get_db)):
    c = db.get(Customer, cid) or _404()
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v)
    db.commit()
    return {"ok": True}


def _order_out(o: Order) -> dict:
    return {"id": o.id, "code": o.code, "status": o.status, "items": o.items, "subtotal": o.subtotal,
            "delivery_charge": o.delivery_charge, "total": o.total, "delivery_zone": o.delivery_zone,
            "customer_name": o.customer_name, "phone": o.phone, "address": o.address,
            "payment_method": o.payment_method, "note": o.note, "created_by": o.created_by,
            "customer_id": o.customer_id, "created_at": iso(o.created_at)}


@admin.get("/orders")
def orders(status: str | None = None, db: Session = Depends(get_db)):
    q = select(Order).order_by(Order.id.desc()).limit(500)
    if status:
        q = q.where(Order.status == status)
    return [_order_out(o) for o in db.scalars(q).all()]


class OrderStatusIn(BaseModel):
    status: str


@admin.patch("/orders/{oid}")
def update_order(oid: int, body: OrderStatusIn, db: Session = Depends(get_db)):
    o = db.get(Order, oid) or _404()
    if body.status not in ORDER_STATUSES:
        raise HTTPException(400, f"status must be one of {ORDER_STATUSES}")
    if body.status == "cancelled" and o.status != "cancelled":
        for it in o.items:
            catalog.adjust_stock(db, it["sku"], it["qty"])
    o.status = body.status
    db.commit()
    return _order_out(o)


class FollowUpIn(BaseModel):
    customer_id: int
    note: str
    due_in_hours: int = 24


@admin.get("/followups")
def followups(db: Session = Depends(get_db)):
    rows = db.scalars(select(FollowUp).where(FollowUp.done == 0).order_by(FollowUp.due_at)).all()
    out = []
    for f in rows:
        c = db.get(Customer, f.customer_id)
        out.append({"id": f.id, "note": f.note, "due_at": iso(f.due_at), "customer_id": f.customer_id,
                    "customer_name": c.name if c else None,
                    "conversation_id": c.conversation.id if c and c.conversation else None})
    return out


@admin.post("/followups")
def add_followup(body: FollowUpIn, db: Session = Depends(get_db)):
    f = FollowUp(customer_id=body.customer_id, note=body.note,
                 due_at=datetime.now(timezone.utc) + timedelta(hours=body.due_in_hours))
    db.add(f)
    db.commit()
    return {"id": f.id}


@admin.post("/followups/{fid}/done")
def followup_done(fid: int, db: Session = Depends(get_db)):
    f = db.get(FollowUp, fid) or _404()
    f.done = 1
    db.commit()
    return {"ok": True}


@admin.get("/stats")
def stats(db: Session = Depends(get_db)):
    def count(q):
        return db.scalar(q) or 0

    bot_msgs = db.scalars(select(Message).where(Message.role == "bot").order_by(Message.id.desc()).limit(200)).all()
    lat = sorted(m.meta.get("llm_ms", 0) + m.meta.get("retrieval_ms", 0) for m in bot_msgs if m.meta.get("llm_ms"))
    return {
        "conversations": count(select(func.count(Conversation.id))),
        "needs_human": count(select(func.count(Conversation.id)).where(Conversation.status == "needs_human")),
        "customers": count(select(func.count(Customer.id))),
        "orders": count(select(func.count(Order.id))),
        "pending_orders": count(select(func.count(Order.id)).where(Order.status == "pending")),
        "revenue": count(select(func.sum(Order.total)).where(Order.status.in_(["confirmed", "shipped", "delivered"]))),
        "messages_today": count(select(func.count(Message.id)).where(
            Message.created_at >= datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))),
        "bot_replies": count(select(func.count(Message.id)).where(Message.role == "bot")),
        "agent_replies": count(select(func.count(Message.id)).where(Message.role == "agent")),
        "median_reply_ms": lat[len(lat) // 2] if lat else None,
        "by_channel": {ch: n for ch, n in db.execute(select(Customer.channel, func.count(Customer.id)).group_by(Customer.channel))},
    }


def _404():
    raise HTTPException(404, "not found")
