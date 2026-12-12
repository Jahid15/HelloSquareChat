"""One entry point for every channel (Messenger, WhatsApp, web chat, test lab)."""
import io
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..llm import costs, runtime
from ..llm.agent import mock_agent, run_agent
from ..llm.trace import Trace
from ..models import Conversation, Customer, Message, PromptText, ReplyTrace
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


def chat_config(override: dict | None = None) -> runtime.ChatConfig:
    """Model from Settings (or the test lab's choice). A broken setting falls back to the .env model."""
    try:
        return runtime.resolve(override)
    except ValueError as e:
        if override:
            raise
        log.warning("chat setting invalid (%s); using %s", e, get_settings().claude_model)
        s = get_settings()
        return runtime.ChatConfig("anthropic", "anthropic", s.claude_model, s.claude_effort)


def save_prompt(db: Session, text: str, sha: str) -> None:
    if not db.get(PromptText, sha):
        db.add(PromptText(sha=sha, text=text))


def trace_record(tr: Trace, cfg_label: str, calls: list[dict], retrieval_ms: int) -> tuple[dict, list[tuple[str, str]]]:
    """Trace as stored: system prompts replaced by their hash, plus totals for the header."""
    prompts = []
    steps = []
    for st in tr.steps:
        if st["kind"] == "prompt" and "system" in st["data"]:
            st = {**st, "data": {k: v for k, v in st["data"].items() if k != "system"}}
            prompts.append((tr_system(tr, st), st["data"]["system_sha"]))
        steps.append(st)
    u = costs.total(calls)
    totals = {
        "total_ms": tr.to_dict()["total_ms"], "retrieval_ms": retrieval_ms,
        "llm_ms": sum(st["ms"] or 0 for st in tr.steps if st["kind"] == "llm"),
        "tools_ms": sum(st["ms"] or 0 for st in tr.steps if st["kind"] == "tool"),
        "llm_calls": len(calls), "cost_usd": u["cost_usd"], "input": u["input"], "cache_read": u["cache_read"],
        "cache_write": u["cache_write"], "output": u["output"], "model": cfg_label,
    }
    return {"steps": steps, "totals": totals}, prompts


def tr_system(tr: Trace, stored_step: dict) -> str:
    for st in tr.steps:
        if st["kind"] == "prompt" and st["data"].get("system_sha") == stored_step["data"]["system_sha"]:
            return st["data"]["system"]
    return ""


def _input_step(tr: Trace, inc_text: str | None, image_path: str | None, channel: str) -> None:
    tr.add("input", "Customer message", (inc_text or "(no text)") + (" + photo" if image_path else ""),
           channel=channel, text=inc_text, image=f"/media/{image_path}" if image_path else None)


def handle_incoming(db: Session, inc: Incoming, override: dict | None = None) -> Outgoing:
    """override (test lab only): {provider, model, effort} for this one message."""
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

    tr = Trace(verbose=inc.channel == "lab")
    _input_step(tr, inc.text, image_path, inc.channel)
    retrieval = retrieve(inc.text, image, tr)
    msg.meta = {"retrieval": retrieval.to_meta()}
    db.commit()  # keep the customer's message even if the AI step fails
    calls: list[dict] = []
    images: list[str] = []
    cfg = chat_config(override)
    try:
        if s.llm_mode == "mock":
            result = mock_agent(retrieval)
            tr.add("decision", "Mock mode", "LLM_MODE=mock: no AI call, the top fact is echoed back")
        else:
            result = run_agent(db, conv, msg, image, retrieval, cfg, tr, s.history_messages)
        reply_meta = {"tools": result.tools_used, "usage": result.usage, "llm_ms": result.ms,
                      "retrieval_ms": retrieval.ms, "model": result.model}
        text, calls = result.text, result.calls
        images = result.images[:5]
        if images:
            reply_meta["images"] = images
    except Exception as e:  # LLM outage: never leave the customer without an answer
        log.exception("agent failed")
        db.rollback()
        conv = db.get(Conversation, conv.id)
        conv.mode, conv.status, conv.handover_reason = "human", "needs_human", f"AI error: {type(e).__name__}"
        text, reply_meta = HANDOVER_FAIL_TEXT, {"error": str(e)[:300], "model": cfg.label}
        tr.add("decision", "AI failed", f"{type(e).__name__}: {str(e)[:200]} → apology sent, chat handed to a human")

    if conv.status == "needs_human":
        conv.unread += 1
        tr.add("decision", "Handed over to a human", conv.handover_reason or "")
    tr.add("output", "Reply sent to the customer", text[:200], text=text, photos=[f"/media/{p}" for p in images],
           channel=inc.channel, handed_over=conv.status == "needs_human",
           delivery={"messenger": "Messenger Send API: text, then each photo as an image attachment",
                     "whatsapp": "WhatsApp Cloud API: text, then each photo as an image message"}.get(
               inc.channel, "Shown in the web chat"))
    bot = Message(conversation_id=conv.id, role="bot", text=text, meta=reply_meta)
    db.add(bot)
    conv.last_message_at = datetime.now(timezone.utc)
    db.flush()
    data, prompts = trace_record(tr, reply_meta.get("model", ""), calls, retrieval.ms)
    for text_, sha in prompts:
        save_prompt(db, text_, sha)
    db.add(ReplyTrace(message_id=bot.id, conversation_id=conv.id, data=data))
    db.commit()
    costs.record(calls, "lab" if inc.channel == "lab" else "chat", conv.id, bot.id)
    return Outgoing(text, bot.id, conv.id, images)


def replay(customer_message_id: int, override: dict | None) -> dict:
    """Answer an earlier customer message again with another model, for comparison.
    Dry run: everything the tools change (orders, stock, profile) is rolled back. Costs are real."""
    from ..db import SessionLocal
    from ..kb.storage import abs_path
    s = get_settings()
    cfg = chat_config(override)
    with SessionLocal() as db:
        msg = db.get(Message, customer_message_id)
        if not msg or msg.role != "customer":
            raise ValueError("not a customer message")
        conv_id = msg.conversation_id
        conv = db.get(Conversation, conv_id)
        image = None
        if msg.image:
            image = Image.open(abs_path(msg.image)).convert("RGB")
        tr = Trace(verbose=True)
        _input_step(tr, msg.text, msg.image, conv.customer.channel)
        tr.add("decision", "Comparison run", f"Re-answering with {cfg.label}. Dry run: orders, stock and profile changes are undone.")
        retrieval = retrieve(msg.text, image, tr)
        calls: list[dict] = []
        try:
            result = (mock_agent(retrieval) if s.llm_mode == "mock"
                      else run_agent(db, conv, msg, image, retrieval, cfg, tr, s.history_messages))
            text, images, calls, error = result.text, result.images[:5], result.calls, None
        except Exception as e:
            text, images, error = "", [], f"{type(e).__name__}: {str(e)[:300]}"
            tr.add("decision", "AI failed", error)
        finally:
            db.rollback()
        tr.add("output", "Reply (not sent)", text[:200], text=text, photos=[f"/media/{p}" for p in images])
        data, prompts = trace_record(tr, cfg.label, calls, retrieval.ms)
        for text_, sha in prompts:
            save_prompt(db, text_, sha)
        db.commit()
    costs.record(calls, "lab", conv_id, None, note=f"compare {cfg.label}")
    return {"config": cfg.public(), "reply": text, "images": [f"/media/{p}" for p in images], "error": error,
            "usage": costs.total(calls), "trace": data}


def agent_reply(db: Session, conv: Conversation, text: str) -> Message:
    m = Message(conversation_id=conv.id, role="agent", text=text, meta={})
    db.add(m)
    conv.unread = 0
    conv.last_message_at = datetime.now(timezone.utc)
    db.commit()
    return m
