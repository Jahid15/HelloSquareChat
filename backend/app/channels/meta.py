"""Facebook Messenger and WhatsApp Cloud API webhooks + send functions.

One Meta app serves both. Webhook URLs:
  Messenger: https://<host>/webhooks/messenger
  WhatsApp:  https://<host>/webhooks/whatsapp
"""
import hashlib
import hmac
import json
import logging
import mimetypes
from collections import OrderedDict

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..db import SessionLocal
from ..kb import storage
from ..models import Message
from ..services.chat import Incoming, get_conversation, handle_incoming

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["meta"])

BOT_TAG = "gg-bot"          # metadata we attach to our own Messenger sends
_seen: OrderedDict[str, None] = OrderedDict()  # Meta retries webhooks: drop duplicates
# Uploaded product photos are reused: Messenger attachment ids never expire, WhatsApp media ids last 30 days.
_attachment_ids: dict[tuple[str, str, int], str] = {}


def _file(path: str) -> tuple[str, bytes, str, int] | None:
    f = storage.abs_path(path)
    if not f.is_file():
        log.warning("photo to send is missing: %s", path)
        return None
    return f.name, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "image/jpeg", int(f.stat().st_mtime)


def _first_time(mid: str) -> bool:
    if mid in _seen:
        return False
    _seen[mid] = None
    if len(_seen) > 5000:
        _seen.popitem(last=False)
    return True


def _graph(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().graph_api_version}/{path}"


async def _verify_signature(request: Request) -> bytes:
    body = await request.body()
    secret = get_settings().meta_app_secret
    if secret:
        sig = request.headers.get("x-hub-signature-256", "")
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise HTTPException(403, "bad signature")
    return body


def _verify(mode: str | None, token: str | None, challenge: str | None) -> Response:
    if mode == "subscribe" and token == get_settings().meta_verify_token:
        return Response(content=challenge or "", media_type="text/plain")
    raise HTTPException(403, "verification failed")


def split_text(text: str, limit: int) -> list[str]:
    parts, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return [p for p in parts if p.strip()]


# ---------------- Messenger ----------------

async def messenger_send(psid: str, text: str, tag: str = BOT_TAG) -> None:
    token = get_settings().messenger_page_token
    if not token:
        log.warning("MESSENGER_PAGE_TOKEN not set; reply not sent")
        return
    async with httpx.AsyncClient(timeout=20) as c:
        for part in split_text(text, 1900):
            r = await c.post(_graph("me/messages"), params={"access_token": token}, json={
                "recipient": {"id": psid}, "messaging_type": "RESPONSE",
                "message": {"text": part, "metadata": tag},
            })
            if r.status_code >= 400:
                log.error("messenger send failed %s %s", r.status_code, r.text[:300])


async def messenger_send_images(psid: str, paths: list[str], tag: str = BOT_TAG) -> None:
    """Sends product photos as real image attachments (uploaded once, then reused by attachment id)."""
    token = get_settings().messenger_page_token
    if not token or not paths:
        return
    async with httpx.AsyncClient(timeout=60) as c:
        for path in paths:
            f = _file(path)
            if not f:
                continue
            name, data, mime, mtime = f
            key = ("messenger", path, mtime)
            try:
                if key in _attachment_ids:
                    r = await c.post(_graph("me/messages"), params={"access_token": token}, json={
                        "recipient": {"id": psid}, "messaging_type": "RESPONSE",
                        "message": {"attachment": {"type": "image", "payload": {"attachment_id": _attachment_ids[key]}},
                                    "metadata": tag}})
                else:
                    msg = {"attachment": {"type": "image", "payload": {"is_reusable": True}}, "metadata": tag}
                    r = await c.post(_graph("me/messages"), params={"access_token": token},
                                     data={"recipient": json.dumps({"id": psid}), "messaging_type": "RESPONSE",
                                           "message": json.dumps(msg)},
                                     files={"filedata": (name, data, mime)})
                    if r.status_code < 400 and r.json().get("attachment_id"):
                        _attachment_ids[key] = r.json()["attachment_id"]
                if r.status_code >= 400:
                    log.error("messenger photo send failed %s %s", r.status_code, r.text[:300])
            except httpx.HTTPError as e:
                log.error("messenger photo send failed: %s", e)


async def messenger_typing(psid: str) -> None:
    token = get_settings().messenger_page_token
    if token:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(_graph("me/messages"), params={"access_token": token},
                         json={"recipient": {"id": psid}, "sender_action": "typing_on"})


async def _messenger_name(psid: str) -> str | None:
    token = get_settings().messenger_page_token
    if not token:
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(_graph(psid), params={"fields": "first_name,last_name", "access_token": token})
            if r.status_code == 200:
                d = r.json()
                return " ".join(x for x in (d.get("first_name"), d.get("last_name")) if x) or None
    except httpx.HTTPError:
        pass
    return None


def _handle(inc: Incoming):
    with SessionLocal() as db:
        return handle_incoming(db, inc)


async def _download(url: str, headers: dict | None = None) -> bytes | None:
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as c:
            r = await c.get(url, headers=headers or {})
            r.raise_for_status()
            return r.content
    except httpx.HTTPError as e:
        log.warning("download failed: %s", e)
        return None


async def _process_messenger(event: dict) -> None:
    msg = event.get("message", {})
    psid = event["sender"]["id"]

    if msg.get("is_echo"):
        # A message sent from our Page. If it isn't from this bot, a human replied in
        # Meta Business Suite / Page inbox: record it and pause the bot for this customer.
        if msg.get("metadata", "").startswith("gg-"):
            return
        customer_id = event["recipient"]["id"]
        with SessionLocal() as db:
            conv = get_conversation(db, "messenger", customer_id)
            db.add(Message(conversation_id=conv.id, role="agent", text=msg.get("text"),
                           meta={"source": "business_suite"}))
            conv.mode, conv.unread = "human", 0
            db.commit()
        return

    text = msg.get("text")
    image = None
    for att in msg.get("attachments", []) or []:
        if att.get("type") == "image" and att.get("payload", {}).get("url"):
            image = await _download(att["payload"]["url"])
            break
    if not text and not image:
        text = "(customer sent a sticker, voice or file that the bot cannot read)"

    await messenger_typing(psid)
    name = await _messenger_name(psid)
    out = await run_in_threadpool(_handle, Incoming("messenger", psid, text, image, name))
    if out.text:
        await messenger_send(psid, out.text)
    await messenger_send_images(psid, out.images)


@router.get("/messenger")
def messenger_verify(mode: str | None = Query(None, alias="hub.mode"),
                     token: str | None = Query(None, alias="hub.verify_token"),
                     challenge: str | None = Query(None, alias="hub.challenge")):
    return _verify(mode, token, challenge)


@router.post("/messenger")
async def messenger_webhook(request: Request, bg: BackgroundTasks):
    await _verify_signature(request)
    data = await request.json()
    if data.get("object") != "page":
        return {"ok": True}
    for entry in data.get("entry", []):
        for event in entry.get("messaging", []):
            mid = event.get("message", {}).get("mid")
            if event.get("message") and mid and _first_time(mid):
                bg.add_task(_process_messenger, event)
    return {"ok": True}  # answer Meta fast; work happens in the background


# ---------------- WhatsApp ----------------

async def whatsapp_send(to: str, text: str) -> None:
    s = get_settings()
    if not (s.whatsapp_token and s.whatsapp_phone_number_id):
        log.warning("WHATSAPP_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set; reply not sent")
        return
    async with httpx.AsyncClient(timeout=20) as c:
        for part in split_text(text, 4000):
            r = await c.post(_graph(f"{s.whatsapp_phone_number_id}/messages"),
                             headers={"Authorization": f"Bearer {s.whatsapp_token}"},
                             json={"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": part}})
            if r.status_code >= 400:
                log.error("whatsapp send failed %s %s", r.status_code, r.text[:300])


async def whatsapp_send_images(to: str, paths: list[str]) -> None:
    """Uploads each photo to WhatsApp media (cached id) and sends it as an image message."""
    s = get_settings()
    if not (s.whatsapp_token and s.whatsapp_phone_number_id) or not paths:
        return
    headers = {"Authorization": f"Bearer {s.whatsapp_token}"}
    async with httpx.AsyncClient(timeout=60) as c:
        for path in paths:
            f = _file(path)
            if not f:
                continue
            name, data, mime, mtime = f
            key = ("whatsapp", path, mtime)
            try:
                if key not in _attachment_ids:
                    r = await c.post(_graph(f"{s.whatsapp_phone_number_id}/media"), headers=headers,
                                     data={"messaging_product": "whatsapp", "type": mime},
                                     files={"file": (name, data, mime)})
                    if r.status_code >= 400:
                        log.error("whatsapp media upload failed %s %s", r.status_code, r.text[:300])
                        continue
                    _attachment_ids[key] = r.json()["id"]
                r = await c.post(_graph(f"{s.whatsapp_phone_number_id}/messages"), headers=headers,
                                 json={"messaging_product": "whatsapp", "to": to, "type": "image",
                                       "image": {"id": _attachment_ids[key]}})
                if r.status_code >= 400:
                    _attachment_ids.pop(key, None)  # expired id: upload again next time
                    log.error("whatsapp photo send failed %s %s", r.status_code, r.text[:300])
            except (httpx.HTTPError, KeyError, ValueError) as e:
                log.error("whatsapp photo send failed: %s", e)


async def _whatsapp_media(media_id: str) -> bytes | None:
    s = get_settings()
    headers = {"Authorization": f"Bearer {s.whatsapp_token}"}
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(_graph(media_id), headers=headers)
            r.raise_for_status()
            url = r.json()["url"]
    except (httpx.HTTPError, KeyError) as e:
        log.warning("whatsapp media lookup failed: %s", e)
        return None
    return await _download(url, headers)


async def _process_whatsapp(m: dict, name: str | None) -> None:
    wa_id = m["from"]
    text, image = None, None
    if m.get("type") == "text":
        text = m["text"]["body"]
    elif m.get("type") == "image":
        image = await _whatsapp_media(m["image"]["id"])
        text = m["image"].get("caption")
    else:
        text = f"(customer sent a {m.get('type')} message that the bot cannot read)"
    out = await run_in_threadpool(_handle, Incoming("whatsapp", wa_id, text, image, name))
    if out.text:
        await whatsapp_send(wa_id, out.text)
    await whatsapp_send_images(wa_id, out.images)


@router.get("/whatsapp")
def whatsapp_verify(mode: str | None = Query(None, alias="hub.mode"),
                    token: str | None = Query(None, alias="hub.verify_token"),
                    challenge: str | None = Query(None, alias="hub.challenge")):
    return _verify(mode, token, challenge)


@router.post("/whatsapp")
async def whatsapp_webhook(request: Request, bg: BackgroundTasks):
    await _verify_signature(request)
    data = await request.json()
    for entry in data.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            names = {c["wa_id"]: c.get("profile", {}).get("name") for c in value.get("contacts", [])}
            for m in value.get("messages", []) or []:  # status updates have no "messages"
                if _first_time(m["id"]):
                    bg.add_task(_process_whatsapp, m, names.get(m["from"]))
    return {"ok": True}


async def send_to_customer(channel: str, external_id: str, text: str) -> None:
    """Used by the dashboard when a human agent replies."""
    if channel == "messenger":
        await messenger_send(external_id, text, tag="gg-dashboard")
    elif channel == "whatsapp":
        await whatsapp_send(external_id, text)
    # web: the web chat polls the conversation, nothing to push
