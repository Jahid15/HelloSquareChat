"""The conversation loop: history + retrieved context + tools -> one reply to the customer.

Two back ends: Claude (Anthropic SDK) and any OpenAI-compatible Chat Completions API. Every step
(prompt, each model call, each tool call) is written to a Trace for the breakdown view."""
import base64
import hashlib
import io
import json
import logging
import time
from dataclasses import dataclass, field

import httpx
from PIL import Image
from sqlalchemy.orm import Session

from ..models import Conversation, Message
from ..rag.retriever import Retrieval
from . import costs
from .claude import client, fallback_kwargs
from .prompts import system_prompt
from .runtime import ChatConfig
from .tools import ATTACH_KEY, DETAIL_KEY, ToolError, run_tool, tool_specs
from .trace import NullTrace, Trace

log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6
CONTEXT_HEADER = "[Shop context for this message, from our systems, not written by the customer]"

# Claude models that accept a role "system" message inside messages[] (keeps the prompt cache warm)
_SYSTEM_MSG = ("claude-opus-5", "claude-opus-4-8", "claude-fable", "claude-mythos", "claude-sonnet-5-5", "claude-haiku-5-5")
_NO_EFFORT = ("claude-haiku-4-5", "claude-sonnet-4-5")
_NO_ADAPTIVE = ("claude-haiku-4-5", "claude-sonnet-4-5")


@dataclass
class AgentResult:
    text: str
    tools_used: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    ms: int = 0
    handed_over: bool = False
    calls: list[dict] = field(default_factory=list)  # tokens + cost of each API request
    images: list[str] = field(default_factory=list)  # product photos to send after the text (paths under DATA_DIR)
    model: str = ""


def image_jpeg(img: Image.Image) -> str:
    im = img.convert("RGB")
    im.thumbnail((1024, 1024))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode()


def image_block(img: Image.Image) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_jpeg(img)}}


def _history(conv: Conversation, current_id: int, limit: int, batch: set[int] | None = None) -> tuple[list[dict], str]:
    """Earlier messages as alternating user/assistant turns (text only).

    Returns (history, pending): pending is text of earlier customer messages that got no reply
    (e.g. sent while the bot was paused), merged into the current turn."""
    # Live reply: everything except the messages being answered (a bot reply saved while this burst
    # was arriving has a higher id than them but came first). Replay: only what came before.
    # Customer messages newer than this burst belong to the next reply.
    keep = ((lambda m: m.id not in batch and (m.role != "customer" or m.id < current_id)) if batch
            else (lambda m: m.id < current_id))
    msgs = [m for m in conv.messages if keep(m) and m.role in ("customer", "bot", "agent")][-limit:]
    out: list[dict] = []
    for m in msgs:
        role = "user" if m.role == "customer" else "assistant"
        text = m.text or ""
        if m.image:
            matched = (m.meta or {}).get("retrieval", {}).get("confident_sku")
            text = f"[sent a photo{f', matched product {matched}' if matched else ''}] {text}"
        if m.role == "agent":
            text = f"[human agent] {text}"
        if not text.strip():
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"] += "\n" + text
        else:
            out.append({"role": role, "content": text})
    while out and out[0]["role"] != "user":
        out.pop(0)
    pending = out.pop()["content"] if out and out[-1]["role"] == "user" else ""
    return out, pending


def _profile(conv: Conversation) -> str:
    c = conv.customer
    known = {k: getattr(c, k) for k in ("name", "phone", "address", "district") if getattr(c, k)}
    return f"Channel: {c.channel}. Known customer profile: {json.dumps(known, ensure_ascii=False) if known else 'nothing yet'}."


def _prompt_step(tr: Trace, cfg: ChatConfig, system: str, history: list, user_text: str, n_images: int,
                 context: str, placement: str, tools: list, params: dict) -> None:
    tr.add("prompt", "Prompt sent to the AI",
           f"{cfg.label} · instructions {len(system):,} chars · {len(history)} earlier messages · "
           f"{len(tools)} tools · context {placement.split(' (')[0]}",
           model=cfg.label, params=params, system_sha=hashlib.sha256(system.encode()).hexdigest()[:16],
           system=system, history=history,
           user={"text": user_text, "image": (f"{n_images} customer photo{'s' if n_images > 1 else ''}, resized to max 1024 px JPEG"
                                               if n_images else None)},
           context=context, context_placement=placement,
           tools=[{"name": t["name"], "description": t["description"]} for t in tools])


def _tool_summary(name: str, args: dict, res: dict) -> str:
    if name == "search_knowledge":
        return f"'{args.get('query')}' → " + ", ".join(r["id"] for r in res.get("results", []))
    if name in ("quote_order", "create_order"):
        return (f"total {res.get('total')} Tk (delivery {res.get('delivery_charge', '?')})"
                + (f", order {res['order_code']}" if res.get("order_code") else ""))
    if name == "send_product_photos":
        return f"{res.get('sent')} photos of {res.get('product')}" + (f" ({res['variant']})" if res.get("variant") else "")
    return json.dumps(res, ensure_ascii=False)[:160]


def _run_tools(tool_uses: list[tuple[str, str, dict]], db: Session, conv: Conversation, result: AgentResult,
               tr: Trace) -> list[tuple[str, str, bool]]:
    """Runs (id, name, input) tool calls. Returns (id, content, is_error) for the model."""
    out = []
    for tid, name, args in tool_uses:
        with tr.step("tool", f"Tool: {name}") as st:
            try:
                res = run_tool(name, args, db, conv)
                paths = res.pop(ATTACH_KEY, [])
                detail = res.pop(DETAIL_KEY, None)
                for p in paths:
                    if p not in result.images:
                        result.images.append(p)
                out.append((tid, json.dumps(res, ensure_ascii=False), False))
                result.tools_used.append({"name": name, "input": args, "ok": True})
                if name == "handover_to_human":
                    result.handed_over = True
                st["summary"] = _tool_summary(name, args, res)
                st["data"] = {"input": args, "output": res, **({"photos_sent": paths} if paths else {}),
                              **({"how_chosen": detail} if detail else {})}
            except ToolError as e:
                out.append((tid, str(e), True))
                result.tools_used.append({"name": name, "input": args, "ok": False, "error": str(e)})
                st["summary"] = f"error → told the AI: {str(e)[:160]}"
                st["data"] = {"input": args, "error": str(e)}
    return out


def run_agent(db: Session, conv: Conversation, msg: "Message | list[Message]", images: "list[Image.Image] | Image.Image | None",
              retrieval: Retrieval, cfg: ChatConfig, trace: Trace | None = None, history_limit: int = 12,
              replay: bool = False) -> AgentResult:
    """msg = the customer message, or the burst of messages answered together (oldest first).
    Earlier customer messages that never got a reply are merged into this turn too.
    replay=True (model comparison): history is only what came before the first of these messages."""
    tr = trace or NullTrace()
    image = [] if images is None else (images if isinstance(images, list) else [images])
    msgs = msg if isinstance(msg, list) else [msg]
    t0 = time.perf_counter()
    history, pending = (_history(conv, msgs[0].id, history_limit) if replay
                        else _history(conv, msgs[-1].id, history_limit, {m.id for m in msgs} if isinstance(msg, list) else None))
    text = "\n".join(x for x in [pending, *(m.text or "" for m in msgs)] if x).strip() or "(customer sent only a picture)"
    context = f"{_profile(conv)}\n\n{retrieval.context() or 'No extra context retrieved.'}"
    run = _anthropic if cfg.kind == "anthropic" else _openai
    result = run(db, conv, history, text, image, context, cfg, tr)
    if not result.text:
        result.text = "জি, আমাদের টিম শীঘ্রই আপনাকে জানাবে।"
    result.usage = costs.total(result.calls)
    result.model = cfg.label
    result.ms = int((time.perf_counter() - t0) * 1000)
    return result


# ---------------- Claude ----------------

def _anthropic(db, conv, history, text, images, context, cfg: ChatConfig, tr: Trace) -> AgentResult:
    model = cfg.model
    system = system_prompt()
    tools = tool_specs()
    content: list[dict] = [image_block(i) for i in images[:4]] + [{"type": "text", "text": text}]
    if model.startswith(_SYSTEM_MSG):
        # Operator channel: context goes in a mid-conversation system message, apart from the customer's words
        messages = history + [{"role": "user", "content": content}, {"role": "system", "content": context}]
        placement = "as a separate system message (kept apart from the customer's words)"
    else:
        content.append({"type": "text", "text": f"{CONTEXT_HEADER}\n{context}"})
        messages = history + [{"role": "user", "content": content}]
        placement = "appended to the customer's turn (this model has no mid-conversation system messages)"
    params: dict = {"model": model, "max_tokens": 4000}
    if not model.startswith(_NO_EFFORT):
        params["output_config"] = {"effort": cfg.effort}
    if tr.verbose and not model.startswith(_NO_ADAPTIVE):
        params["thinking"] = {"type": "adaptive", "display": "summarized"}  # lab: show a summary of its reasoning
    _prompt_step(tr, cfg, system, history, text, len(images[:4]), context, placement, tools,
                 {**params, "prompt_cache": "automatic (cache_control ephemeral)"})

    result = AgentResult(text="")
    extra = fallback_kwargs(model)
    for n in range(1, MAX_TOOL_ROUNDS + 1):
        t = time.perf_counter()
        resp = client().beta.messages.create(system=system, tools=tools, messages=messages,
                                             cache_control={"type": "ephemeral"}, **params, **extra)
        call = costs.usage_of(resp, model, int((time.perf_counter() - t) * 1000))
        result.calls.append(call)
        blocks = []
        for b in resp.content:
            if b.type == "text":
                blocks.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                blocks.append({"type": "tool_use", "name": b.name, "input": b.input})
            elif b.type == "thinking":
                blocks.append({"type": "thinking", "text": getattr(b, "thinking", "") or "(reasoning not shown by the API)"})
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        tr.add("llm", f"AI call {n}",
               f"{resp.stop_reason} · {costs.fmt_tokens(call)} · ${call['cost_usd']:.5f}"
               + (f" · wants {', '.join(b.name for b in tool_uses)}" if tool_uses else ""),
               ms=call["ms"], model=call["model"], stop_reason=resp.stop_reason, output=blocks, usage=call)

        if resp.stop_reason == "refusal":
            result.text = "দুঃখিত, এই বিষয়ে আমি সাহায্য করতে পারছি না। আমাদের একজন প্রতিনিধি শীঘ্রই উত্তর দেবেন।"
            conv.mode, conv.status, conv.handover_reason = "human", "needs_human", "AI declined the request"
            result.handed_over = True
            tr.add("decision", "AI declined", "Safety refusal → conversation handed to a human")
            return result
        said = "\n".join(b.text for b in resp.content if b.type == "text").strip()
        if resp.stop_reason != "tool_use" or not tool_uses:
            result.text = said or result.text  # empty last turn: keep what it wrote next to its tool call
            return result
        if said:
            result.text = said
        messages.append({"role": "assistant", "content": resp.content})
        outs = _run_tools([(b.id, b.name, b.input) for b in tool_uses], db, conv, result, tr)
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": i, "content": c, **({"is_error": True} if e else {})} for i, c, e in outs]})
    result.text = "একটু অপেক্ষা করুন, আমাদের একজন প্রতিনিধি আপনাকে উত্তর দেবেন।"
    tr.add("decision", "Too many tool rounds", f"Stopped after {MAX_TOOL_ROUNDS} calls → holding reply")
    return result


# ---------------- OpenAI-compatible (OpenAI, Gemini, OpenRouter, Groq, DeepSeek, Ollama...) ----------------

def _openai_tools(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["input_schema"]}} for t in tools]


def _openai(db, conv, history, text, images, context, cfg: ChatConfig, tr: Trace) -> AgentResult:
    system = system_prompt()
    tools = tool_specs() if cfg.tools else []
    if images and not cfg.vision:
        tr.add("decision", "Photo not sent to this model", f"{cfg.model} cannot read images, so it gets only the text "
               "and what the photo search found")
        text = f"[customer sent {len(images)} photo{'s' if len(images) > 1 else ''}; see the shop context for what it matched]\n{text}"
        images = []
    if not cfg.tools:
        tr.add("decision", "No tools for this model", f"{cfg.model} does not support tool calls on OpenRouter: "
               "it can answer from the context but cannot send photos or place orders")
    user: list[dict] = [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_jpeg(i)}"}}
                        for i in images[:4]] + [{"type": "text", "text": text}]
    messages: list[dict] = ([{"role": "system", "content": system}] + history
                            + [{"role": "system", "content": f"{CONTEXT_HEADER}\n{context}"}, {"role": "user", "content": user}])
    params = {"model": cfg.model, "max_tokens": 4000}
    _prompt_step(tr, cfg, system, history, text, len(images[:4]), context,
                 "as a system message just before the customer's turn", tools, {**params, "base_url": cfg.base_url})
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    if cfg.provider == "openrouter":  # app attribution shown in the OpenRouter dashboard
        headers.update({"HTTP-Referer": "https://github.com/Jahid15/HelloSquareChat", "X-Title": "HelloSquareChat AI Support"})
    result = AgentResult(text="")
    with httpx.Client(timeout=120) as http:
        for n in range(1, MAX_TOOL_ROUNDS + 1):
            t = time.perf_counter()
            r = http.post(f"{cfg.base_url}/chat/completions", headers=headers,
                          json={**params, "messages": messages, **({"tools": _openai_tools(tools)} if tools else {})})
            ms = int((time.perf_counter() - t) * 1000)
            if r.status_code >= 400:
                raise RuntimeError(f"{cfg.name} returned {r.status_code}: {r.text[:300]}")
            d = r.json()
            u = d.get("usage") or {}
            prompt = u.get("prompt_tokens") or 0
            cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            out = u.get("completion_tokens") or 0
            p_cached = cfg.price_cached if cfg.price_cached is not None else cfg.price_in
            usd = ((prompt - cached) * cfg.price_in + cached * p_cached + out * cfg.price_out) / 1e6
            if isinstance(u.get("cost"), (int, float)):  # OpenRouter reports what it actually charged
                usd = float(u["cost"])
            call = {"model": f"{cfg.provider}/{d.get('model') or cfg.model}", "input": prompt - cached, "output": out,
                    "cache_read": cached, "cache_write": 0, "web_searches": 0, "ms": ms, "cost_usd": round(usd, 6)}
            result.calls.append(call)
            choice = (d.get("choices") or [{}])[0]
            m = choice.get("message") or {}
            calls = m.get("tool_calls") or []
            tr.add("llm", f"AI call {n}",
                   f"{choice.get('finish_reason')} · {costs.fmt_tokens(call)} · ${call['cost_usd']:.5f}"
                   + (f" · wants {', '.join(c['function']['name'] for c in calls)}" if calls else ""),
                   ms=ms, model=call["model"], stop_reason=choice.get("finish_reason"), usage=call,
                   output=([{"type": "text", "text": m["content"]}] if m.get("content") else [])
                   + [{"type": "tool_use", "name": c["function"]["name"], "input": c["function"].get("arguments")} for c in calls],
                   **({"price_note": "Cost as charged by OpenRouter"} if isinstance(u.get("cost"), (int, float))
                      else {"price_note": "No prices set for this provider in Settings, so cost shows $0"}
                      if not (cfg.price_in or cfg.price_out) else {}))
            said = (m.get("content") or "").strip()
            if not calls:
                # Many models (Gemini, GPT) write the reply together with the tool call and then end with an
                # empty message: keep the text they already wrote.
                result.text = said or result.text
                if not said and result.text:
                    tr.add("decision", "Reply text came with the tool call",
                           "The model wrote its answer next to the tool request and ended with an empty message; that text is sent")
                return result
            if said:
                result.text = said
            messages.append({"role": "assistant", "content": m.get("content"), "tool_calls": calls})
            parsed = []
            for c in calls:
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                parsed.append((c["id"], c["function"]["name"], args))
            for tid, content, _ in _run_tools(parsed, db, conv, result, tr):
                messages.append({"role": "tool", "tool_call_id": tid, "content": content})
    result.text = "একটু অপেক্ষা করুন, আমাদের একজন প্রতিনিধি আপনাকে উত্তর দেবেন।"
    tr.add("decision", "Too many tool rounds", f"Stopped after {MAX_TOOL_ROUNDS} calls → holding reply")
    return result


def mock_agent(retrieval: Retrieval) -> AgentResult:
    """No-LLM reply for load tests and offline demos: echoes the top retrieved fact."""
    t0 = time.perf_counter()
    if retrieval.confident_sku:
        text = f"This looks like our product {retrieval.confident_sku}."
    elif retrieval.text_hits:
        text = retrieval.text_hits[0]["text"][:300]
    else:
        text = "Thanks for your message! A team member will reply soon."
    return AgentResult(text=text, ms=int((time.perf_counter() - t0) * 1000), model="mock")
