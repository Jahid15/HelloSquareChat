"""One entry point for every channel (Messenger, WhatsApp, web chat)."""
import io
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..llm import costs
from ..llm.agent import mock_agent, run_agent
from ..models import Conversation, Customer, Message
from ..rag.retriever import retrieve

log = logging.getLogger(__name__)

HANDOVER_FAIL_TEXT = "দুঃখিত, এই মুহূর্তে উত্তর দিতে সমস্যা হচ্ছে। আমাদের একজন প্রতিনিধি শীঘ্রই আপনাকে উত্তর দেবেন।"


@dataclass
class Incoming:
    channel: str            # messenger | whatsapp | web
    external_id: str        # PSID, WhatsApp number, or web session id
    text: str | None = None
    image_bytes: bytes | None = None
    name: str | None = None


@dataclass
class Outgoing:
    text: str | None        # None: no automatic reply (conversation is with a human)
    message_id: int | None
    conversation_id: int
    images: list[str] = field(default_factory=list)  # product photos (paths under DATA_DIR) sent after the text


def get_conversation(db: Session, channel: str, external_id: str, name: str | None = None) -> Conversation:
    cust = db.scalar(select(Customer).where(Customer.channel == channel, Customer.external_id == external_id))
    if not cust:
        cust = Customer(channel=channel, external_id=external_id, name=name)
        db.add(cust)
        db.flush()
    elif name and not cust.name:
        cust.name = name
    if not cust.conversation:
        db.add(Conversation(customer_id=cust.id))
        db.flush()
        db.refresh(cust)
    return cust.conversation


def save_upload(data: bytes) -> tuple[str, Image.Image]:
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    up = get_settings().uploads_dir
    up.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.jpg"
    img.save(up / name, format="JPEG", quality=88)
    return f"uploads/{name}", img


def handle_incoming(db: Session, inc: Incoming) -> Outgoing:
    s = get_settings()
    conv = get_conversation(db, inc.channel, inc.external_id, inc.name)
    image = image_path = None
    if inc.image_bytes:
        try:
            image_path, image = save_upload(inc.image_bytes)
        except Exception as e:
            log.warning("bad image from %s: %s", inc.external_id, e)

    msg = Message(conversation_id=conv.id, role="customer", text=inc.text, image=image_path, meta={})
    db.add(msg)
    conv.last_message_at = datetime.now(timezone.utc)
    if conv.status == "closed":
        conv.status = "open"
    db.flush()
    db.refresh(conv)

    if conv.mode == "human":
        conv.unread += 1
        db.commit()
        return Outgoing(None, None, conv.id)

    retrieval = retrieve(inc.text, image)
    msg.meta = {"retrieval": retrieval.to_meta()}
    db.commit()  # keep the customer's message even if the AI step fails
    calls: list[dict] = []
    try:
        result = mock_agent(retrieval) if s.llm_mode == "mock" else run_agent(db, conv, msg, image, retrieval)
        reply_meta = {"tools": result.tools_used, "usage": result.usage, "llm_ms": result.ms,
                      "retrieval_ms": retrieval.ms, "model": s.claude_model if s.llm_mode != "mock" else "mock"}
        text, calls = result.text, result.calls
        images = result.images[:5]
        if images:
            reply_meta["images"] = images
    except Exception as e:  # LLM outage: never leave the customer without an answer
        log.exception("agent failed")
        db.rollback()
        conv = db.get(Conversation, conv.id)
        conv.mode, conv.status, conv.handover_reason = "human", "needs_human", f"AI error: {type(e).__name__}"
        text, reply_meta, images = HANDOVER_FAIL_TEXT, {"error": str(e)[:300]}, []

    if conv.status == "needs_human":
        conv.unread += 1
    bot = Message(conversation_id=conv.id, role="bot", text=text, meta=reply_meta)
    db.add(bot)
    conv.last_message_at = datetime.now(timezone.utc)
    db.commit()
    costs.record(calls, "chat", conv.id, bot.id)
    return Outgoing(text, bot.id, conv.id, images)


def agent_reply(db: Session, conv: Conversation, text: str) -> Message:
    m = Message(conversation_id=conv.id, role="agent", text=text, meta={})
    db.add(m)
    conv.unread = 0
    conv.last_message_at = datetime.now(timezone.utc)
    db.commit()
    return m
