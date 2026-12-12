"""The advisor: Claude acting as an experienced Bangladeshi f-commerce owner who reviews what the
shop owner typed and points out gaps, loopholes and questions, with best practices.

One review = one Claude conversation that ends with a call to the `submit_review` tool (strict schema).
The advisor may search the web (a few searches) to check current market practice; it must cite the
pages it used and must not invent statistics or other companies' policies.
Reviews run in a background thread; the result is stored on the section / product row.
"""
import json
import logging
import threading
from datetime import datetime, timezone

from ..config import get_settings
from ..db import SessionLocal
from ..llm import claude
from . import questions as qb
from .catalog import get_meta, media_for, section_rows, set_meta
from .models import KbProduct, KbSection
from .schema import SECTIONS, check_product, check_section, section

log = logging.getLogger(__name__)

SYSTEM = """You are the advisor inside a knowledge-base builder for a Bangladeshi Facebook / WhatsApp shop (f-commerce). You think like an owner who has run online shops in Bangladesh for over ten years: Facebook pages, Messenger and WhatsApp orders, cash on delivery, Steadfast / Pathao / RedX / Paperfly couriers, bKash and Nagad advances, fake orders and parcel refusals, return disputes, Eid rush, customers who write in Bangla, Banglish and English.

The shop owner is filling in forms that become the knowledge of the shop's AI sales assistant. That assistant will answer real customers and take orders using ONLY what is written here. Your job: find what is missing, unclear, risky or contradictory before customers find it.

What to look for:
- Loopholes: a rule that a customer or the courier could exploit, or that leaves the bot unable to answer (e.g. COD everywhere with no advance and no rule for customers who refused parcels before; "7-day return" with no condition about the box or who pays delivery; refund method without a time).
- Contradictions between sections or with products (free delivery threshold vs offers, warranty in product vs warranty section, returnable product vs non-returnable list).
- Questions a real customer will ask that the data cannot answer yet. Ask the owner directly, e.g. "Should you take pre-orders for this product?", "What happens if the courier damages it?", "Which size should someone 5'6\" and 65 kg take?".
- Bangladesh specifics: delivery zones and charges, COD fee, advance rules, remote areas, Eid / hartal delays, payment proof (transaction ID / last digits), legal wording (no medical claims, honest about replicas / master copies, consumer rights).
- For products: honest product type, specs customers ask about, photos per variant, aliases in Bangla script and Banglish, objections and how to answer them.

Rules:
- Each finding must be specific to THIS shop's data and say exactly what to add or change. No generic advice.
- Write in simple English. Put ready-to-use text in suggested_value whenever you can (a policy sentence, a list, a number), so the owner can press Apply. For list fields give comma-separated values. Leave it empty if you can't suggest a value.
- best_practice: how experienced Bangladeshi online shops usually handle this, in one or two sentences. Only name a specific company (Daraz, Rokomari, Chaldal, Ghorer Bazar, Pickaboo, Othoba...) or give a number/statistic when a web search result in this conversation supports it, and then put the page URL in sources. Otherwise describe the practice without naming anyone and leave sources empty.
- severity: critical = the bot will give a wrong or harmful answer or the shop will lose money; important = customers will ask and the bot can't answer; suggestion = would improve sales or trust; question = you need the owner's decision.
- field_key: the exact field key from the data that the finding is about ("" if none). For whole-shop reviews use "section_key.field_key" or "product:CODE.field_key".
- Don't repeat findings the owner dismissed, and don't ask questions the owner already answered.
- At most 12 findings, most important first. Search the web at most a few times and only when it adds real value.
- When done, call submit_review exactly once."""

SUBMIT_REVIEW = {
    "name": "submit_review",
    "description": "Submit the finished review of the shop owner's data.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "Two sentences: overall state and the most important fix."},
            "completeness": {"type": "integer", "description": "0-100: how ready this is for real customers."},
            "findings": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["critical", "important", "suggestion", "question"]},
                    "field_key": {"type": "string"},
                    "title": {"type": "string", "description": "Short, under 10 words."},
                    "message": {"type": "string", "description": "What is wrong or what to decide, and why it matters."},
                    "suggested_value": {"type": "string"},
                    "best_practice": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["severity", "field_key", "title", "message", "suggested_value", "best_practice", "sources"],
                "additionalProperties": False,
            }},
        },
        "required": ["summary", "completeness", "findings"],
        "additionalProperties": False,
    },
}

PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-sonnet-5-5": (2.0, 10.0),
          "claude-haiku-5-5": (0.10, 0.50), "claude-fable-5-2": (8.0, 40.0)}

_running: set[str] = set()
_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tools() -> list[dict]:
    tools = [SUBMIT_REVIEW]
    if get_settings().advisor_web_search:
        # no user_location: the API does not accept country BD; the prompt already says Bangladesh
        tools.insert(0, {"type": "web_search_20260318", "name": "web_search", "max_uses": 3})
    return tools


def _owner_notes(answers: list, dismissed: list, open_qs: list) -> str:
    out = []
    if answers:
        out.append("Owner's answers to earlier questions:\n" + "\n".join(
            f"- {a['question']} -> {a['answer']}" for a in answers if a.get("answer")))
    if dismissed:
        out.append("Findings the owner dismissed (do not repeat):\n" + "\n".join(f"- {d}" for d in dismissed))
    if open_qs:
        out.append("Built-in questions already shown to the owner (don't repeat them word for word; you may go "
                   "deeper):\n" + "\n".join(f"- {q['question']}" for q in open_qs))
    return "\n\n".join(out)


def _section_prompt(db, key: str) -> str:
    rows = section_rows(db)
    row = rows.get(key)
    data = row.data if row else {}
    s = section(key)
    others = {k: r.data for k, r in rows.items() if k not in (key, "faq")}
    checklist = check_section(key, data)
    open_qs = qb.open_questions(qb.section_questions(key, data), row.answers if row else [])
    return (f"Review the '{s['title']}' section.\n\n"
            f"Field definitions (key, label, type, options):\n{json.dumps(s['fields'], ensure_ascii=False)}\n\n"
            f"The owner's data for this section:\n{json.dumps(data, ensure_ascii=False, indent=1)}\n\n"
            f"Automatic checklist already shown: {json.dumps([c['text'] for c in checklist], ensure_ascii=False)}\n\n"
            f"Other sections of the shop, for contradictions:\n{json.dumps(others, ensure_ascii=False)[:12000]}\n\n"
            + _owner_notes(row.answers if row else [], row.dismissed if row else [], open_qs))


def _product_prompt(db, p: KbProduct) -> str:
    media = [{"kind": m.kind, "variant_id": m.variant_id, "label": m.label, "status": m.status,
              "original_name": m.original_name, "warnings": (m.checks or {}).get("warnings", [])}
             for m in media_for(db, p.id)]
    secs = {k: r.data for k, r in section_rows(db).items() if k in ("delivery", "payment", "returns", "warranty",
                                                                     "order_process", "offers")}
    checklist = check_product(p.data, [{**m, "status": m["status"]} for m in media])
    open_qs = qb.open_questions(qb.product_questions(p.data, media, secs), p.answers)
    return (f"Review the product {p.code}.\n\nProduct data (fields, options, variants with price and stock):\n"
            f"{json.dumps(p.data, ensure_ascii=False, indent=1)}\n\nUploaded files:\n{json.dumps(media, ensure_ascii=False)}\n\n"
            f"Automatic checklist already shown: {json.dumps([c['text'] for c in checklist], ensure_ascii=False)}\n\n"
            f"Shop policies, for contradictions:\n{json.dumps(secs, ensure_ascii=False)[:10000]}\n\n"
            + _owner_notes(p.answers, p.dismissed, open_qs))


def _shop_prompt(db) -> str:
    from .catalog import products
    rows = section_rows(db)
    prods = [{"code": p.code, **{k: p.data.get(k) for k in ("name", "status", "category", "grade", "warranty",
                                                             "returnable", "preorder")},
              "variants": [{"sku": v["sku"], "options": v.get("options"), "price": v.get("price"), "stock": v.get("stock")}
                           for v in p.data.get("variants") or []]}
             for p in products(db, active_only=False)]
    faq = (rows.get("faq").data.get("items") if rows.get("faq") else []) or []
    meta = get_meta(db, "shop_review")
    return ("Review the WHOLE shop: every section and the product list, looking especially for contradictions "
            "between sections and for gaps that will make the assistant fail with real customers.\n\n"
            f"Sections:\n{json.dumps({k: r.data for k, r in rows.items() if k != 'faq'}, ensure_ascii=False)[:30000]}\n\n"
            f"FAQ questions ({len(faq)}): {json.dumps([i.get('q') for i in faq], ensure_ascii=False)}\n\n"
            f"Products:\n{json.dumps(prods, ensure_ascii=False)[:15000]}\n\n"
            + _owner_notes([], meta.get("dismissed", []), []))


def run_review(scope: str, target: str) -> dict:
    """scope: section | product | shop. Blocking; call through start_review for the background version."""
    s = get_settings()
    model = s.advisor_model
    with SessionLocal() as db:
        if scope == "section":
            prompt = _section_prompt(db, target)
        elif scope == "product":
            prompt = _product_prompt(db, db.get(KbProduct, int(target)))
        else:
            prompt = _shop_prompt(db)

    messages = [{"role": "user", "content": prompt}]
    usage = {"input": 0, "output": 0, "cache_read": 0, "web_searches": 0}
    review = None
    for _ in range(6):
        resp = claude.client().beta.messages.create(
            model=model, max_tokens=16000, system=SYSTEM, messages=messages, tools=_tools(),
            output_config={"effort": s.advisor_effort}, **claude.fallback_kwargs(model),
        )
        u = resp.usage
        usage["input"] += u.input_tokens
        usage["output"] += u.output_tokens
        usage["cache_read"] += u.cache_read_input_tokens or 0
        stu = getattr(u, "server_tool_use", None)
        usage["web_searches"] += getattr(stu, "web_search_requests", 0) or 0 if stu else 0
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined to review this content")
        call = next((b for b in resp.content if b.type == "tool_use" and b.name == "submit_review"), None)
        if call:
            review = dict(call.input)
            break
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "pause_turn":  # a long web search turn: let it continue
            continue
        messages.append({"role": "user", "content": "Now call submit_review with your findings."})
    if review is None:
        raise RuntimeError("the advisor did not return a review")
    pin, pout = PRICES.get(model, (4.0, 20.0))
    usage["cost_usd"] = round(usage["input"] / 1e6 * pin + usage["output"] / 1e6 * pout
                              + usage["web_searches"] * 0.01, 4)
    review.update(at=_now(), model=model, usage=usage, status="done")
    return review


def _save(scope: str, target: str, review: dict) -> None:
    with SessionLocal() as db:
        if scope == "shop":
            set_meta(db, "shop_review", {**review, "dismissed": get_meta(db, "shop_review").get("dismissed", [])})
        elif scope == "product":
            db.get(KbProduct, int(target)).review = review
        else:
            row = db.get(KbSection, target) or KbSection(key=target, data={})
            row.review = review
            db.add(row)
        db.commit()


def start_review(scope: str, target: str) -> bool:
    """Runs a review in the background. False if the same review is already running."""
    key = f"{scope}:{target}"
    with _lock:
        if key in _running:
            return False
        _running.add(key)
    _save(scope, target, {"status": "running", "at": _now()})

    def work():
        try:
            _save(scope, target, run_review(scope, target))
        except Exception as e:
            log.exception("review %s failed", key)
            _save(scope, target, {"status": "error", "error": str(e)[:400], "at": _now()})
        finally:
            with _lock:
                _running.discard(key)

    threading.Thread(target=work, name=f"advisor-{key}", daemon=True).start()
    return True


def visible_findings(review: dict, dismissed: list) -> list[dict]:
    gone = set(dismissed or [])
    return [f for f in (review or {}).get("findings", []) if f["title"] not in gone]


SECTION_KEYS = [s["key"] for s in SECTIONS]
