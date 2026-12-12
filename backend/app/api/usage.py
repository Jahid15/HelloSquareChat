"""Usage page: what Claude costs, per message, per conversation, per day, and an estimated balance.

Anthropic has no endpoint for the prepaid credit balance. The owner types the balance shown on the
Console's billing page; the remaining balance is that figure minus the spend this ledger recorded since.
With ANTHROPIC_ADMIN_KEY set, /official also reads Anthropic's own cost report (lags by a few hours).
"""
import os
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..kb import catalog
from ..llm import costs, runtime
from ..models import ApiCall, Conversation, Customer
from .routes import conversation_usage, iso, require_admin

router = APIRouter(prefix="/api/admin/usage", tags=["usage"], dependencies=[Depends(require_admin)])
BD = timezone(timedelta(hours=6))  # days are counted in Bangladesh time
BALANCE_KEY = "api_balance"


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


_SUMS = (func.count(ApiCall.id), func.coalesce(func.sum(ApiCall.cost_usd), 0.0),
         func.coalesce(func.sum(ApiCall.input_tokens), 0), func.coalesce(func.sum(ApiCall.cache_read), 0),
         func.coalesce(func.sum(ApiCall.cache_write), 0), func.coalesce(func.sum(ApiCall.output_tokens), 0))


def _row(r) -> dict:
    calls, usd, inp, cr, cw, out = r
    prompt = inp + cr + cw
    return {"calls": calls, "cost_usd": round(usd, 6), "input": inp, "cache_read": cr, "cache_write": cw,
            "output": out, "cache_hit": round(cr / prompt, 3) if prompt else 0.0}


def _period(db: Session, since: datetime | None) -> dict:
    q = select(*_SUMS)
    if since:
        q = q.where(ApiCall.created_at >= since)
    return _row(db.execute(q).one())


def _memory() -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        return {"process_mb": round(psutil.Process(os.getpid()).memory_info().rss / 2**20),
                "system_used_mb": round(vm.used / 2**20), "system_total_mb": round(vm.total / 2**20),
                "system_percent": vm.percent}
    except Exception:  # psutil missing: the page still works
        return {}


@router.get("")
def summary(db: Session = Depends(get_db)):
    s = get_settings()
    now = datetime.now(timezone.utc)
    # start of today in Bangladesh, as UTC (SQLite stores times without a zone, all in UTC)
    today_bd = datetime.now(BD).replace(hour=0, minute=0, second=0, microsecond=0)
    today = today_bd.astimezone(timezone.utc)
    periods = {
        "today": _period(db, today),
        "7d": _period(db, now - timedelta(days=7)),
        "30d": _period(db, now - timedelta(days=30)),
        "all": _period(db, None),
    }
    since30 = now - timedelta(days=30)
    by_source = {src: _row(r) for src, *r in db.execute(
        select(ApiCall.source, *_SUMS).where(ApiCall.created_at >= since30).group_by(ApiCall.source))}
    by_model = {m: _row(r) for m, *r in db.execute(
        select(ApiCall.model, *_SUMS).where(ApiCall.created_at >= since30).group_by(ApiCall.model))}

    # daily spend for the last 14 days, by source
    start = today - timedelta(days=13)
    days: dict[str, dict] = {(today_bd - timedelta(days=13 - i)).date().isoformat(): defaultdict(float) for i in range(14)}
    for created, src, usd in db.execute(select(ApiCall.created_at, ApiCall.source, ApiCall.cost_usd)
                                        .where(ApiCall.created_at >= start)):
        d = _utc(created).astimezone(BD).date().isoformat()
        if d in days:
            days[d][src] += usd
    daily = [{"date": d, "total": round(sum(v.values()), 6), **{k: round(x, 6) for k, x in v.items()}}
             for d, v in days.items()]

    # one bot reply = all API requests made for it (tool rounds included)
    replies: dict[int, dict] = {}
    for mid, usd, inp, cr, cw, out in db.execute(
            select(ApiCall.message_id, ApiCall.cost_usd, ApiCall.input_tokens, ApiCall.cache_read,
                   ApiCall.cache_write, ApiCall.output_tokens)
            .where(ApiCall.source == "chat", ApiCall.created_at >= since30, ApiCall.message_id.is_not(None))):
        r = replies.setdefault(mid, {"usd": 0.0, "prompt": 0, "cached": 0, "out": 0, "calls": 0, "context": 0})
        r["usd"] += usd
        r["prompt"] += inp + cr + cw
        r["cached"] += cr
        r["out"] += out
        r["calls"] += 1
        r["context"] = max(r["context"], inp + cr + cw)
    n = len(replies)
    avg = {
        "replies": n,
        "cost_usd": round(sum(r["usd"] for r in replies.values()) / n, 6) if n else 0,
        "context_tokens": round(sum(r["context"] for r in replies.values()) / n) if n else 0,
        "output_tokens": round(sum(r["out"] for r in replies.values()) / n) if n else 0,
        "requests": round(sum(r["calls"] for r in replies.values()) / n, 2) if n else 0,
        "cache_hit": round(sum(r["cached"] for r in replies.values()) / max(1, sum(r["prompt"] for r in replies.values())), 3),
        "max_cost_usd": round(max((r["usd"] for r in replies.values()), default=0), 6),
    }

    bal = catalog.get_meta(db, BALANCE_KEY)
    balance = None
    if bal.get("credit_usd") is not None:
        set_at = datetime.fromisoformat(bal["set_at"])
        spent = db.scalar(select(func.coalesce(func.sum(ApiCall.cost_usd), 0.0)).where(ApiCall.created_at >= set_at))
        remaining = bal["credit_usd"] - spent
        balance = {"credit_usd": bal["credit_usd"], "set_at": bal["set_at"], "spent_since": round(spent, 6),
                   "remaining_usd": round(remaining, 4),
                   "replies_left": int(remaining / avg["cost_usd"]) if avg["cost_usd"] and remaining > 0 else None}

    from ..services.chat import chat_config
    cfg = chat_config()
    chat_price = (costs.price(cfg.model) if cfg.kind == "anthropic"
                  else (cfg.price_in, cfg.price_out, cfg.price_cached if cfg.price_cached is not None else cfg.price_in, 0))
    return {
        "periods": periods, "by_source": by_source, "by_model": by_model, "daily": daily, "per_reply": avg,
        "balance": balance, "memory": _memory(),
        "models": {"chat": cfg.label, "advisor": s.advisor_model, "media": s.media_model or s.claude_model},
        "chat_price_per_mtok": {"input": chat_price[0], "output": chat_price[1], "cache_read": chat_price[2],
                                "cache_write": chat_price[3]},
        "official_configured": bool(s.anthropic_admin_key),
        "usd_bdt": runtime.load(db)["usd_bdt"],
        "llm_mode": s.llm_mode,
    }


class BalanceIn(BaseModel):
    credit_usd: float | None = Field(None, ge=0, le=100000)


@router.put("/balance")
def set_balance(body: BalanceIn, db: Session = Depends(get_db)):
    catalog.set_meta(db, BALANCE_KEY, {"credit_usd": body.credit_usd,
                                       "set_at": datetime.now(timezone.utc).isoformat()} if body.credit_usd is not None else {})
    db.commit()
    return {"ok": True}


@router.get("/conversations")
def top_conversations(limit: int = 20, db: Session = Depends(get_db)):
    rows = db.execute(select(ApiCall.conversation_id, *_SUMS, func.count(func.distinct(ApiCall.message_id)))
                      .where(ApiCall.conversation_id.is_not(None)).group_by(ApiCall.conversation_id)
                      .order_by(func.sum(ApiCall.cost_usd).desc()).limit(min(limit, 100))).all()
    convs = {c.id: c for c in db.scalars(select(Conversation).where(Conversation.id.in_([r[0] for r in rows])))}
    out = []
    for cid, *sums, replies in rows:
        c = convs.get(cid)
        cu: Customer | None = c.customer if c else None
        out.append({"conversation_id": cid, "customer": (cu.name or cu.external_id) if cu else "?",
                    "channel": cu.channel if cu else None, "replies": replies,
                    "last_message_at": iso(c.last_message_at) if c else None, **_row(sums)})
    return out


@router.get("/recent")
def recent(limit: int = 50, source: str | None = None, db: Session = Depends(get_db)):
    q = select(ApiCall).order_by(ApiCall.id.desc()).limit(min(limit, 500))
    if source:
        q = q.where(ApiCall.source == source)
    return [{"id": c.id, "at": iso(c.created_at), "source": c.source, "model": c.model, "input": c.input_tokens,
             "cache_read": c.cache_read, "cache_write": c.cache_write, "output": c.output_tokens,
             "web_searches": c.web_searches, "cost_usd": c.cost_usd, "ms": c.ms,
             "conversation_id": c.conversation_id, "message_id": c.message_id, "note": c.note}
            for c in db.scalars(q)]


@router.get("/conversation/{cid}")
def one_conversation(cid: int, db: Session = Depends(get_db)):
    """Totals plus a per-message breakdown (used by the test chat to show what each reply cost)."""
    per: dict[int, dict] = {}
    for c in db.scalars(select(ApiCall).where(ApiCall.conversation_id == cid)):
        if c.message_id is None:
            continue
        d = per.setdefault(c.message_id, {"cost_usd": 0.0, "input": 0, "cache_read": 0, "cache_write": 0,
                                          "output": 0, "calls": 0, "context": 0, "model": c.model})
        d["cost_usd"] = round(d["cost_usd"] + c.cost_usd, 6)
        for k, v in (("input", c.input_tokens), ("cache_read", c.cache_read), ("cache_write", c.cache_write),
                     ("output", c.output_tokens)):
            d[k] += v
        d["calls"] += 1
        d["context"] = max(d["context"], c.input_tokens + c.cache_read + c.cache_write)
    return {"total": conversation_usage(db, cid), "messages": per}


# ---------------- Anthropic's own cost report (optional, needs an Admin API key) ----------------
_official: dict = {"at": 0.0, "data": None}


@router.get("/official")
def official(days: int = 30):
    key = get_settings().anthropic_admin_key
    if not key:
        return {"configured": False}
    if _official["data"] and time.time() - _official["at"] < 600 and _official["data"].get("days") == days:
        return _official["data"]
    now = datetime.now(timezone.utc)
    start = max(datetime.combine(date(2026, 1, 1), datetime.min.time(), timezone.utc),
                (now - timedelta(days=min(days, 31))).replace(hour=0, minute=0, second=0, microsecond=0))
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "anthropic-beta": "analytics-usage-cost-2026-08-24"}
    params: dict = {"starting_at": start.isoformat().replace("+00:00", "Z"), "group_by[]": "model", "limit": 1000}
    by_model: dict[str, float] = defaultdict(float)
    refreshed = None
    try:
        with httpx.Client(timeout=20) as c:
            for _ in range(20):
                r = c.get("https://api.anthropic.com/v1/organizations/analytics/cost", headers=headers, params=params)
                if r.status_code >= 400:
                    raise HTTPException(502, f"Anthropic cost report: {r.status_code} {r.text[:200]}")
                d = r.json()
                refreshed = d.get("data_refreshed_at") or refreshed
                for row in d.get("data") or []:
                    for item in row.get("results") or [row]:  # tolerate both flat and bucketed rows
                        if item.get("amount") is not None:
                            by_model[item.get("model") or "other"] += float(item["amount"]) / 100  # cents -> USD
                if not d.get("has_more"):
                    break
                params["page"] = d.get("next_page")
    except httpx.HTTPError as e:
        raise HTTPException(502, f"could not reach Anthropic: {e}") from e
    data = {"configured": True, "days": days, "since": start.isoformat(), "refreshed_at": refreshed,
            "total_usd": round(sum(by_model.values()), 4), "by_model": {k: round(v, 4) for k, v in by_model.items()},
            "note": "Anthropic's own figure for the whole organization (every app using it). Lags by up to a day."}
    _official.update(at=time.time(), data=data)
    return data
