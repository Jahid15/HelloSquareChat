"""Claude conversation loop: history + retrieved context + tools -> one reply to the customer."""
import base64
import io
import json
import logging
import time
from dataclasses import dataclass, field

from PIL import Image
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Conversation, Message
from ..rag.retriever import Retrieval
from .claude import client, fallback_kwargs
from .prompts import system_prompt
from .tools import ATTACH_KEY, ToolError, run_tool, tool_specs

log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 6


@dataclass
class AgentResult:
    text: str
    tools_used: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    ms: int = 0
    handed_over: bool = False
    images: list[str] = field(default_factory=list)  # product photos to send after the text (paths under DATA_DIR)


def _system() -> str:
    return system_prompt()  # rebuilt only when the knowledge base changes


def image_block(img: Image.Image) -> dict:
    im = img.convert("RGB")
    im.thumbnail((1024, 1024))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


def _history(conv: Conversation, current_id: int, limit: int) -> tuple[list[dict], str]:
    """Earlier messages as alternating user/assistant turns (text only).

    Returns (history, pending): pending is text of earlier customer messages that got no reply
    (e.g. sent while the bot was paused), merged into the current turn."""
    msgs = [m for m in conv.messages if m.id != current_id and m.role in ("customer", "bot", "agent")][-limit:]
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


def run_agent(db: Session, conv: Conversation, msg: Message, image: Image.Image | None, retrieval: Retrieval) -> AgentResult:
    s = get_settings()
    t0 = time.perf_counter()
    history, pending = _history(conv, msg.id, s.history_messages)

    content: list[dict] = []
    if image is not None:
        content.append(image_block(image))
    text = "\n".join(x for x in (pending, msg.text or "") if x).strip()
    content.append({"type": "text", "text": text or "(customer sent only a picture)"})

    messages = history + [
        {"role": "user", "content": content},
        # Operator channel: retrieved context and profile go in a mid-conversation system message,
        # kept apart from the customer's words (prompt-injection safe, keeps the cached prefix).
        {"role": "system", "content": f"{_profile(conv)}\n\n{retrieval.context() or 'No extra context retrieved.'}"},
    ]

    result = AgentResult(text="")
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    extra = fallback_kwargs(s.claude_model)

    for _ in range(MAX_TOOL_ROUNDS):
        resp = client().beta.messages.create(
            model=s.claude_model,
            max_tokens=4000,
            system=_system(),
            tools=tool_specs(),
            messages=messages,
            output_config={"effort": s.claude_effort},
            cache_control={"type": "ephemeral"},
            **extra,
        )
        u = resp.usage
        usage["input"] += u.input_tokens
        usage["output"] += u.output_tokens
        usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
        usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0

        if resp.stop_reason == "refusal":
            result.text = "দুঃখিত, এই বিষয়ে আমি সাহায্য করতে পারছি না। আমাদের একজন প্রতিনিধি শীঘ্রই উত্তর দেবেন।"
            conv.mode, conv.status, conv.handover_reason = "human", "needs_human", "AI declined the request"
            result.handed_over = True
            break

        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not tool_uses:
            result.text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
            break

        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for tu in tool_uses:
            try:
                out = run_tool(tu.name, tu.input, db, conv)
                for path in out.pop(ATTACH_KEY, []):
                    if path not in result.images:
                        result.images.append(path)
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(out, ensure_ascii=False)})
                result.tools_used.append({"name": tu.name, "input": tu.input, "ok": True})
                if tu.name == "handover_to_human":
                    result.handed_over = True
            except ToolError as e:
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": str(e), "is_error": True})
                result.tools_used.append({"name": tu.name, "input": tu.input, "ok": False, "error": str(e)})
        messages.append({"role": "user", "content": results})
    else:
        result.text = "একটু অপেক্ষা করুন, আমাদের একজন প্রতিনিধি আপনাকে উত্তর দেবেন।"

    if not result.text:
        result.text = "জি, আমাদের টিম শীঘ্রই আপনাকে জানাবে।"
    result.usage = usage
    result.ms = int((time.perf_counter() - t0) * 1000)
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
    return AgentResult(text=text, ms=int((time.perf_counter() - t0) * 1000))
