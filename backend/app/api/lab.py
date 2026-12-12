"""Admin test lab: chat as a customer with any model, see the full breakdown of each reply,
re-run a message on other models to compare, and change the AI used for customers (Settings)."""
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..db import SessionLocal, get_db
from ..llm import costs, openrouter, runtime
from ..llm.claude import client
from ..models import Customer, Message, PromptText, ReplyTrace
from ..services.chat import Incoming, busy, handle_incoming, replay
from .routes import _msg_out, conversation_usage, require_admin

router = APIRouter(prefix="/api/admin", tags=["lab"], dependencies=[Depends(require_admin)])


def _override(provider: str, model: str, effort: str) -> dict | None:
    o = {k: v for k, v in {"provider": provider, "model": model, "effort": effort}.items() if v}
    if o:
        try:
            runtime.resolve(o)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    return o or None


def _lab_handle(inc: Incoming, override: dict | None, wait: bool):
    with SessionLocal() as db:
        return handle_incoming(db, inc, override, wait=wait)


@router.post("/lab/chat")
async def lab_chat(session_id: str = Form(...), text: str = Form(""), provider: str = Form(""), model: str = Form(""),
                   effort: str = Form(""), image: UploadFile | None = File(None), wait: bool = Form(True)):
    data = await image.read() if image and image.filename else None
    if data and len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "image too large (max 8 MB)")
    if not text.strip() and not data:
        raise HTTPException(400, "send text or an image")
    out = await run_in_threadpool(_lab_handle, Incoming("lab", session_id[:120], text.strip() or None, data, "Test lab"),
                                  _override(provider, model, effort), wait)
    return {"reply": out.text, "message_id": out.message_id, "conversation_id": out.conversation_id,
            "images": [f"/media/{x}" for x in out.images], "customer_message_id": out.customer_message_id,
            "answers": out.answers}


@router.get("/lab/{session_id}")
def lab_history(session_id: str, db: Session = Depends(get_db)):
    cust = db.scalar(select(Customer).where(Customer.channel == "lab", Customer.external_id == session_id))
    if not cust or not cust.conversation:
        return {"messages": [], "conversation_id": None, "usage": None, "typing": False}
    c = cust.conversation
    traced = set(db.scalars(select(ReplyTrace.message_id).where(ReplyTrace.conversation_id == c.id)))
    return {"messages": [{**_msg_out(m), "has_trace": m.id in traced} for m in c.messages if m.role != "system"],
            "conversation_id": c.id, "mode": c.mode, "usage": conversation_usage(db, c.id), "typing": busy(c.id)}


@router.get("/traces/{message_id}")
def get_trace(message_id: int, db: Session = Depends(get_db)):
    t = db.get(ReplyTrace, message_id)
    if not t:
        raise HTTPException(404, "No breakdown for this message (replies made before this feature have none)")
    return with_prompts(db, t.data)


def with_prompts(db: Session, data: dict) -> dict:
    """Puts the stored system prompt text back into the prompt steps."""
    steps = []
    for st in data["steps"]:
        sha = st.get("data", {}).get("system_sha") if st["kind"] == "prompt" else None
        if sha:
            p = db.get(PromptText, sha)
            st = {**st, "data": {**st["data"], "system": p.text if p else "(not stored)"}}
        steps.append(st)
    return {**data, "steps": steps}


class CompareIn(BaseModel):
    message_id: int                     # a customer message
    configs: list[dict]                 # [{provider, model, effort}]


@router.post("/lab/compare")
async def compare(body: CompareIn, db: Session = Depends(get_db)):
    if not 1 <= len(body.configs) <= 4:
        raise HTTPException(400, "compare 1 to 4 models at a time")
    m = db.get(Message, body.message_id)
    if not m or m.role != "customer":
        raise HTTPException(400, "pick a customer message")
    for c in body.configs:
        _override(c.get("provider", ""), c.get("model", ""), c.get("effort", ""))

    def one(cfg: dict) -> dict:
        try:
            r = replay(body.message_id, cfg)
            with SessionLocal() as s:
                r["trace"] = with_prompts(s, r["trace"])
            return r
        except Exception as e:  # one failing model must not hide the others
            return {"config": cfg, "reply": "", "images": [], "error": f"{type(e).__name__}: {str(e)[:300]}",
                    "usage": costs.total([]), "trace": None}

    def run_all():
        with ThreadPoolExecutor(max_workers=len(body.configs)) as ex:
            return list(ex.map(one, body.configs))

    return {"message": {"id": m.id, "text": m.text, "image": f"/media/{m.image}" if m.image else None},
            "results": await run_in_threadpool(run_all)}


# ---------------- settings: which AI answers customers ----------------

@router.get("/settings/llm")
def get_settings_llm(db: Session = Depends(get_db)):
    return runtime.public(db)


@router.get("/settings/openrouter/models")
def openrouter_models(q: str = "", limit: int = 60, tools_only: bool = False, refresh: bool = False):
    """Search OpenRouter's model list (prices in USD per 1M tokens, newest first)."""
    if refresh:
        openrouter.catalog(refresh=True)
    models = openrouter.catalog()
    return {"models": openrouter.search(q, min(max(limit, 1), 200), tools_only), "total": len(models),
            "has_key": openrouter.has_key()}


@router.put("/settings/openrouter")
def put_openrouter(body: dict, db: Session = Depends(get_db)):
    """{"models": [ids]}: the OpenRouter models shown in the model pickers."""
    return {"models": runtime.set_openrouter_models(db, body.get("models") or [])}


@router.get("/settings/openrouter/key")
def openrouter_key():
    """Checks the key and shows its spend / credit left (OpenRouter's /key endpoint)."""
    if not openrouter.has_key():
        return {"ok": False, "error": "No key: add OPENROUTER_API_KEY=... to backend/.env and restart the backend"}
    try:
        r = httpx.get(f"{openrouter.BASE_URL}/key", headers={"Authorization": f"Bearer {openrouter.api_key()}"}, timeout=20)
        if r.status_code >= 400:
            return {"ok": False, "error": f"{r.status_code}: {r.text[:200]}"}
        d = r.json().get("data") or {}
        return {"ok": True, "usage_usd": d.get("usage"), "limit_usd": d.get("limit"),
                "remaining_usd": d.get("limit_remaining"), "free_tier": d.get("is_free_tier")}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


@router.put("/settings/reply-wait")
def put_reply_wait(body: dict, db: Session = Depends(get_db)):
    """{"quiet": seconds between two messages that still count as one, "max": optional cap}"""
    try:
        return runtime.set_reply_wait(db, float(body["quiet"]), float(body["max"]) if body.get("max") not in (None, "") else None)
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(400, str(e) if isinstance(e, ValueError) else "send {\"quiet\": seconds}") from e


@router.put("/settings/llm")
def put_settings_llm(body: dict, db: Session = Depends(get_db)):
    try:
        runtime.save(db, body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return runtime.public(db)


class PingIn(BaseModel):
    provider: str
    model: str


@router.post("/settings/llm/test")
def test_provider(body: PingIn):
    """Sends one tiny request to check the key, URL and model name."""
    try:
        cfg = runtime.resolve({"provider": body.provider, "model": body.model})
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    t = time.perf_counter()
    try:
        if cfg.kind == "anthropic":
            r = client().messages.create(model=cfg.model, max_tokens=64,
                                         messages=[{"role": "user", "content": "Reply with just: OK"}])
            reply = "".join(b.text for b in r.content if b.type == "text")
        else:
            with httpx.Client(timeout=60) as h:
                r = h.post(f"{cfg.base_url}/chat/completions",
                           headers={"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {},
                           json={"model": cfg.model, "max_tokens": 64,
                                 "messages": [{"role": "user", "content": "Reply with just: OK"}]})
                if r.status_code >= 400:
                    return {"ok": False, "error": f"{r.status_code}: {r.text[:300]}"}
                reply = r.json()["choices"][0]["message"].get("content") or ""
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    return {"ok": True, "ms": int((time.perf_counter() - t) * 1000), "reply": reply.strip()[:100], "model": cfg.label}
