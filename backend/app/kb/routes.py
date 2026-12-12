"""Dashboard API for the knowledge-base builder: /api/admin/kb/..."""
import hashlib
import re
import shutil
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..api.routes import require_admin
from ..config import get_settings
from ..db import get_db
from . import advisor, media, storage
from . import questions as qb
from .build import build_status, start_build
from .catalog import bump_version, get_meta, make_variants, new_variant_id, sections, set_meta
from .models import KbMedia, KbProduct, KbSection
from .schema import COMMON_FIELDS, COURIERS, MEDIA_RULES, PRODUCT_FIELDS, SECTIONS, check_product, check_section, score, section

kb = APIRouter(prefix="/api/admin/kb", dependencies=[Depends(require_admin)])
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,23}$")


def _iso(dt):
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat() if dt else None


def _404(what="not found"):
    raise HTTPException(404, what)


# ---------------- output helpers ----------------

def media_out(m: KbMedia) -> dict:
    c = m.checks or {}
    return {"id": m.id, "kind": m.kind, "product_id": m.product_id, "variant_id": m.variant_id,
            "section_key": m.section_key, "original_name": m.original_name, "url": "/media/" + m.path,
            "path": m.path, "size": m.size, "status": m.status, "stage": m.stage, "label": m.label,
            "caption": m.caption, "warnings": c.get("warnings", []), "error": c.get("error") or c.get("ai_error"),
            "ai": c.get("ai"), "info": {k: c[k] for k in ("width", "height", "sharpness", "video", "chars") if k in c},
            "transcript": m.transcript, "transcript_clean": m.transcript_clean,
            "frames": ["/media/" + f for f in (m.frames or [])][:8], "created_at": _iso(m.created_at)}


def _media_dicts(rows: list[KbMedia]) -> list[dict]:
    return [{"kind": m.kind, "variant_id": m.variant_id, "status": m.status, "original_name": m.original_name}
            for m in rows]


def _review_out(review: dict, dismissed: list) -> dict:
    if not review:
        return {}
    return {**{k: v for k, v in review.items() if k != "findings"},
            "findings": advisor.visible_findings(review, dismissed)}


def _product_media(db, pid: int) -> list[KbMedia]:
    return db.scalars(select(KbMedia).where(KbMedia.product_id == pid).order_by(KbMedia.id)).all()


def _product_summary(db, p: KbProduct, secs: dict) -> dict:
    rows = _product_media(db, p.id)
    items = check_product(p.data, _media_dicts(rows))
    qs = qb.open_questions(qb.product_questions(p.data, _media_dicts(rows), secs), p.answers)
    thumb = next((m for m in rows if m.kind == "image" and m.status != "error"), None)
    review = _review_out(p.review, p.dismissed)
    return {"id": p.id, "code": p.code, "name": p.data.get("name"), "status": p.data.get("status"),
            "variants": len([v for v in p.data.get("variants") or [] if v.get("active", True)]),
            "score": score(items), "missing": sum(1 for i in items if i["level"] == "missing"),
            "recommended": sum(1 for i in items if i["level"] == "recommended"), "questions": len(qs),
            "findings": len(review.get("findings", [])), "review_status": review.get("status"),
            "media": {k: sum(1 for m in rows if m.kind == k) for k in ("image", "video", "audio", "document")},
            "processing": sum(1 for m in rows if m.status in ("queued", "processing")),
            "thumb": "/media/" + thumb.path if thumb else None}


def _product_out(db, p: KbProduct) -> dict:
    rows = _product_media(db, p.id)
    secs = sections(db)
    items = check_product(p.data, _media_dicts(rows))
    return {"id": p.id, "code": p.code, "data": p.data, "checklist": items, "score": score(items),
            "questions": qb.open_questions(qb.product_questions(p.data, _media_dicts(rows), secs), p.answers),
            "answers": p.answers or [], "review": _review_out(p.review, p.dismissed), "dismissed": p.dismissed or [],
            "media": [media_out(m) for m in rows], "updated_at": _iso(p.updated_at)}


def _section_out(db, key: str) -> dict:
    s = section(key) or _404("unknown section")
    row = db.get(KbSection, key)
    data = row.data if row else {}
    items = check_section(key, data)
    att = db.scalars(select(KbMedia).where(KbMedia.section_key == key).order_by(KbMedia.id)).all()
    return {"key": key, "title": s["title"], "data": data, "checklist": items, "score": score(items),
            "questions": qb.open_questions(qb.section_questions(key, data), row.answers if row else []),
            "answers": (row.answers if row else []) or [],
            "review": _review_out(row.review if row else {}, row.dismissed if row else []),
            "dismissed": (row.dismissed if row else []) or [], "media": [media_out(m) for m in att],
            "updated_at": _iso(row.updated_at) if row else None}


# ---------------- schema & overview ----------------

@kb.get("/schema")
def get_schema():
    return {"sections": SECTIONS, "common_fields": COMMON_FIELDS, "product_fields": PRODUCT_FIELDS,
            "media_rules": MEDIA_RULES, "couriers": COURIERS,
            "accept": sorted(storage.EXT_KIND), "max_mb": {k: v >> 20 for k, v in storage.MAX_BYTES.items()}}


@kb.get("/overview")
def overview(db: Session = Depends(get_db)):
    rows = {r.key: r for r in db.scalars(select(KbSection))}
    secs = {k: r.data for k, r in rows.items()}
    out_s = []
    for s in SECTIONS:
        row = rows.get(s["key"])
        data = row.data if row else {}
        items = check_section(s["key"], data)
        review = _review_out(row.review if row else {}, row.dismissed if row else [])
        out_s.append({"key": s["key"], "title": s["title"], "icon": s.get("icon"), "score": score(items),
                      "missing": sum(1 for i in items if i["level"] == "missing"),
                      "recommended": sum(1 for i in items if i["level"] == "recommended"),
                      "questions": len(qb.open_questions(qb.section_questions(s["key"], data), row.answers if row else [])),
                      "findings": len(review.get("findings", [])), "review_status": review.get("status")})
    prods = [_product_summary(db, p, secs) for p in db.scalars(select(KbProduct).order_by(KbProduct.sort, KbProduct.id))]
    active = [p for p in prods if p["status"] == "active"]
    scores = [s["score"] for s in out_s] + [p["score"] for p in active]
    sr = get_meta(db, "shop_review")
    s = get_settings()
    return {
        "sections": out_s, "products": prods,
        "overall": round(sum(scores) / len(scores)) if scores else 0,
        "build": build_status(),
        "shop_review": _review_out(sr, sr.get("dismissed", [])) if sr else {},
        "ai": {"media_ai": media.ai_enabled(), "media_model": media.media_model(), "advisor_model": s.advisor_model,
               "advisor_ready": s.llm_mode != "mock", "web_search": s.advisor_web_search,
               "transcriber": bool(media.transcriber()), "ffmpeg": bool(media._ffmpeg())},
        "queue": db.query(KbMedia).filter(KbMedia.status.in_(("queued", "processing"))).count(),
    }


# ---------------- sections ----------------

@kb.get("/sections/{key}")
def get_section(key: str, db: Session = Depends(get_db)):
    return _section_out(db, key)


class DataIn(BaseModel):
    data: dict


@kb.put("/sections/{key}")
def put_section(key: str, body: DataIn, db: Session = Depends(get_db)):
    section(key) or _404("unknown section")
    row = db.get(KbSection, key) or KbSection(key=key, data={})
    row.data = body.data
    flag_modified(row, "data")
    db.add(row)
    bump_version(db)
    db.commit()
    return _section_out(db, key)


# ---------------- products ----------------

@kb.get("/products/{pid}")
def get_product(pid: int, db: Session = Depends(get_db)):
    return _product_out(db, db.get(KbProduct, pid) or _404())


class NewProductIn(BaseModel):
    name: str
    code: str | None = None


def _next_code(db) -> str:
    codes = set(db.scalars(select(KbProduct.code)))
    n = len(codes) + 1
    while f"P{n:03d}" in codes:
        n += 1
    return f"P{n:03d}"


@kb.post("/products")
def create_product(body: NewProductIn, db: Session = Depends(get_db)):
    code = (body.code or "").strip().upper() or _next_code(db)
    if not CODE_RE.match(code):
        raise HTTPException(400, "Code: 2-24 capital letters, digits or '-', e.g. GG-EB01")
    if db.scalar(select(KbProduct).where(KbProduct.code == code)):
        raise HTTPException(400, f"Product code {code} already exists")
    sort = (db.scalar(select(KbProduct.sort).order_by(KbProduct.sort.desc()).limit(1)) or 0) + 1
    p = KbProduct(code=code, sort=sort, data={"name": body.name.strip(), "status": "draft", "options": [],
                                               "variants": make_variants(code, [], [])})
    db.add(p)
    bump_version(db)
    db.commit()
    return _product_out(db, p)


def _check_variants(db, p: KbProduct, variants: list[dict]) -> None:
    skus = [str(v.get("sku", "")).strip().upper() for v in variants]
    if any(not s for s in skus) or len(set(skus)) != len(skus):
        raise HTTPException(400, "Every variant needs its own SKU")
    for other in db.scalars(select(KbProduct).where(KbProduct.id != p.id)):
        clash = set(skus) & {v.get("sku", "").upper() for v in other.data.get("variants") or []}
        if clash:
            raise HTTPException(400, f"SKU {clash.pop()} is already used by {other.code}")
    for v, s in zip(variants, skus):
        v["sku"] = s
        v["id"] = v.get("id") or new_variant_id()
        for k in ("price", "regular_price", "stock"):
            if v.get(k) in ("", None):
                v[k] = None
            else:
                try:
                    v[k] = int(float(v[k]))
                except (TypeError, ValueError):
                    raise HTTPException(400, f"{s}: {k} must be a number")


@kb.put("/products/{pid}")
def put_product(pid: int, body: DataIn, db: Session = Depends(get_db)):
    p = db.get(KbProduct, pid) or _404()
    data = dict(body.data)
    if not str(data.get("name") or "").strip():
        raise HTTPException(400, "Product name is required")
    variants = data.get("variants") or []
    _check_variants(db, p, variants)
    p.data = data
    flag_modified(p, "data")
    # keep the folders in step: product renamed or variant options changed -> move its files
    ids = {v["id"] for v in variants}
    for m in _product_media(db, p.id):
        if m.variant_id and m.variant_id not in ids:
            m.variant_id = None  # variant deleted: keep the file as a shared one
        storage.place(m, p)  # no-op when the file is already where it belongs
        storage.write_sidecar(m, p)
    storage.prune_empty(storage.catalog_dir() / "products")
    bump_version(db)
    db.commit()
    return _product_out(db, p)


class OptionsIn(BaseModel):
    options: list[dict]


@kb.post("/products/{pid}/variants")
def generate_variants(pid: int, body: OptionsIn, db: Session = Depends(get_db)):
    """Creates every combination of the option values (keeps price/stock of variants that exist)."""
    p = db.get(KbProduct, pid) or _404()
    opts = [{"name": str(o.get("name", "")).strip(), "values": [str(v).strip() for v in o.get("values") or [] if str(v).strip()]}
            for o in body.options if str(o.get("name", "")).strip()]
    variants = make_variants(p.code, opts, p.data.get("variants") or [])
    if len(variants) > 200:
        raise HTTPException(400, f"{len(variants)} combinations is too many; keep it under 200")
    _check_variants(db, p, variants)
    p.data = {**p.data, "options": opts, "variants": variants}
    flag_modified(p, "data")
    bump_version(db)
    db.commit()
    return _product_out(db, p)


@kb.delete("/products/{pid}")
def delete_product(pid: int, db: Session = Depends(get_db)):
    p = db.get(KbProduct, pid) or _404()
    for m in _product_media(db, p.id):
        storage.remove_files(m)
        db.delete(m)
    shutil.rmtree(storage.product_dir(p), ignore_errors=True)
    db.delete(p)
    bump_version(db)
    db.commit()
    return {"ok": True}


class OrderIn(BaseModel):
    ids: list[int]


@kb.post("/products/order")
def reorder_products(body: OrderIn, db: Session = Depends(get_db)):
    for i, pid in enumerate(body.ids):
        p = db.get(KbProduct, pid)
        if p:
            p.sort = i
    bump_version(db)
    db.commit()
    return {"ok": True}


# ---------------- media ----------------

async def _save_upload(db, f: UploadFile, product: KbProduct | None, variant_id: str | None,
                       section_key: str | None) -> dict:
    kind = storage.kind_for(f.filename or "")
    if not kind:
        return {"name": f.filename, "ok": False, "error": "File type not supported"}
    if section_key and kind != "document":
        return {"name": f.filename, "ok": False, "error": "Policy sections take documents (txt, md, pdf, csv)"}
    dest = storage.dest_path(product, variant_id, kind, f.filename, section_key)
    h, size = hashlib.sha256(), 0
    with open(dest, "wb") as out:
        while chunk := await f.read(1 << 20):
            size += len(chunk)
            if size > storage.MAX_BYTES[kind]:
                out.close()
                dest.unlink(missing_ok=True)
                return {"name": f.filename, "ok": False,
                        "error": f"Too big (max {storage.MAX_BYTES[kind] >> 20} MB for {kind})"}
            h.update(chunk)
            out.write(chunk)
    sha = h.hexdigest()
    q = select(KbMedia).where(KbMedia.sha256 == sha)
    q = q.where(KbMedia.product_id == product.id) if product else q.where(KbMedia.section_key == section_key)
    dup = db.scalar(q)
    if dup:
        dest.unlink(missing_ok=True)
        return {"name": f.filename, "ok": False, "error": f"Already uploaded as '{dup.original_name}'"}
    m = KbMedia(product_id=product.id if product else None, variant_id=variant_id, section_key=section_key,
                kind=kind, original_name=f.filename, path=storage.rel(dest), sha256=sha, size=size,
                status="queued", stage="waiting", checks={})
    db.add(m)
    db.flush()
    return {"name": f.filename, "ok": True, "id": m.id, "kind": kind}


@kb.post("/products/{pid}/media")
async def upload_product_media(pid: int, files: list[UploadFile] = File(...), variant_id: str = Form(""),
                               db: Session = Depends(get_db)):
    p = db.get(KbProduct, pid) or _404()
    vid = variant_id or None
    if vid and vid not in {v["id"] for v in p.data.get("variants") or []}:
        raise HTTPException(400, "unknown variant")
    results = [await _save_upload(db, f, p, vid, None) for f in files]
    db.commit()
    media.enqueue()
    return {"results": results, "product": _product_out(db, p)}


@kb.post("/sections/{key}/media")
async def upload_section_media(key: str, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    section(key) or _404("unknown section")
    results = [await _save_upload(db, f, None, None, key) for f in files]
    db.commit()
    media.enqueue()
    return {"results": results, "section": _section_out(db, key)}


class MediaPatch(BaseModel):
    variant_id: str | None = None
    move_to_shared: bool = False
    label: str | None = None
    caption: str | None = None
    transcript: str | None = None


@kb.patch("/media/{mid}")
def patch_media(mid: int, body: MediaPatch, db: Session = Depends(get_db)):
    m = db.get(KbMedia, mid) or _404()
    p = db.get(KbProduct, m.product_id) if m.product_id else None
    if body.move_to_shared:
        m.variant_id = None
    elif body.variant_id is not None and p:
        if body.variant_id not in {v["id"] for v in p.data.get("variants") or []}:
            raise HTTPException(400, "unknown variant")
        m.variant_id = body.variant_id
    if body.label is not None:
        m.label = storage.slug(body.label, 20) if body.label.strip() else None
    if body.caption is not None:
        m.caption = body.caption.strip() or None
    if body.transcript is not None:  # typed by the owner: AI cleans and fact-checks it again
        m.transcript, m.transcript_clean = body.transcript.strip(), None
        m.checks = {**(m.checks or {}), "manual_transcript": True}
        m.status, m.stage = "queued", "waiting"
    storage.place(m, p)
    storage.write_sidecar(m, p)
    bump_version(db)
    db.commit()
    media.enqueue()
    return media_out(m)


@kb.post("/media/{mid}/reprocess")
def reprocess_media(mid: int, db: Session = Depends(get_db)):
    m = db.get(KbMedia, mid) or _404()
    m.status, m.stage = "queued", "waiting"
    db.commit()
    media.enqueue()
    return media_out(m)


@kb.post("/media/{mid}/accept")
def accept_media(mid: int, db: Session = Depends(get_db)):
    """Owner checked the warnings and keeps the file as it is."""
    m = db.get(KbMedia, mid) or _404()
    m.checks = {**(m.checks or {}), "accepted_warnings": (m.checks or {}).get("warnings", []), "warnings": []}
    if m.status == "needs_attention":
        m.status = "ready"
    bump_version(db)
    db.commit()
    return media_out(m)


@kb.delete("/media/{mid}")
def delete_media(mid: int, db: Session = Depends(get_db)):
    m = db.get(KbMedia, mid) or _404()
    storage.remove_files(m)
    storage.prune_empty(storage.catalog_dir() / "products")
    db.delete(m)
    bump_version(db)
    db.commit()
    return {"ok": True}


@kb.get("/media/{mid}")
def get_media(mid: int, db: Session = Depends(get_db)):
    return media_out(db.get(KbMedia, mid) or _404())


# ---------------- questions, advisor findings ----------------

class Target(BaseModel):
    scope: str  # section | product | shop
    target: str = ""


def _row(db, t: Target):
    if t.scope == "product":
        return db.get(KbProduct, int(t.target)) or _404()
    if t.scope == "section":
        section(t.target) or _404("unknown section")
        row = db.get(KbSection, t.target)
        if not row:
            row = KbSection(key=t.target, data={})
            db.add(row)
        return row
    raise HTTPException(400, "scope must be section or product")


def _out(db, t: Target):
    if t.scope == "product":
        return _product_out(db, db.get(KbProduct, int(t.target)))
    if t.scope == "section":
        return _section_out(db, t.target)
    return overview(db)


class AnswerIn(Target):
    id: str
    question: str
    answer: str
    field: str | None = None


@kb.post("/answer")
def answer(body: AnswerIn, db: Session = Depends(get_db)):
    row = _row(db, body)
    ans = [a for a in row.answers or [] if a["id"] != body.id]
    if body.answer.strip():
        ans.append({"id": body.id, "question": body.question, "answer": body.answer.strip(),
                    "at": datetime.now(timezone.utc).isoformat()})
    row.answers = ans
    flag_modified(row, "answers")
    # yes/no answers also fill the related checkbox field (e.g. pre-order)
    if body.field:
        a = body.answer.strip().lower()
        if a.startswith(("yes", "ha", "hya")) or a.startswith("no"):
            row.data = {**row.data, body.field: not a.startswith("no")}
            flag_modified(row, "data")
    bump_version(db)
    db.commit()
    return _out(db, body)


class DismissIn(Target):
    title: str


@kb.post("/dismiss")
def dismiss(body: DismissIn, db: Session = Depends(get_db)):
    if body.scope == "shop":
        sr = get_meta(db, "shop_review")
        sr["dismissed"] = list({*sr.get("dismissed", []), body.title})
        set_meta(db, "shop_review", sr)
    else:
        row = _row(db, body)
        row.dismissed = list({*(row.dismissed or []), body.title})
        flag_modified(row, "dismissed")
    db.commit()
    return _out(db, body)


@kb.post("/review")
def review(body: Target):
    s = get_settings()
    if s.llm_mode == "mock":
        raise HTTPException(400, "The advisor needs Claude (LLM_MODE=claude and an API key)")
    if body.scope not in ("section", "product", "shop"):
        raise HTTPException(400, "bad scope")
    if not advisor.start_review(body.scope, body.target):
        raise HTTPException(409, "A review is already running")
    return {"started": True}


class ApplyIn(Target):
    field_key: str
    value: str


def _fields_for(scope: str, key: str) -> list[dict]:
    if scope == "product":
        return PRODUCT_FIELDS + COMMON_FIELDS
    s = section(key)
    return (s["fields"] if s else []) + COMMON_FIELDS


def _coerce(fd: dict | None, value: str, current):
    v = value.strip()
    if fd is None:
        return None
    t = fd["type"]
    if t in ("number", "money"):
        m = re.search(r"-?\d+(\.\d+)?", v.replace(",", ""))
        if not m:
            raise HTTPException(400, f"{fd['label']} needs a number")
        n = float(m.group())
        return int(n) if n.is_integer() else n
    if t == "bool":
        return v.lower().startswith(("yes", "true", "on"))
    if t in ("tags", "multiselect"):
        items = [x.strip() for x in re.split(r"[,\n;]", v) if x.strip()]
        if t == "multiselect":
            opts = {o.lower(): o for o in fd.get("options") or []}
            items = [opts[x.lower()] for x in items if x.lower() in opts]
            if not items:
                raise HTTPException(400, f"None of those are options of {fd['label']}")
        return list(dict.fromkeys(list(current or []) + items)) if t == "tags" else items
    if t == "select":
        opts = {o.lower(): o for o in fd.get("options") or []}
        if v.lower() not in opts:
            raise HTTPException(400, f"'{v}' is not an option of {fd['label']}")
        return opts[v.lower()]
    if t == "keyvalue":
        rows = list(current or [])
        for line in v.splitlines() or [v]:
            label, _, val = line.partition(":")
            if label.strip():
                rows.append({"label": label.strip(), "value": val.strip()})
        return rows
    if t in ("table", "qa_list"):
        raise HTTPException(400, "This field is a table: edit it in the form")
    return v


@kb.post("/apply")
def apply(body: ApplyIn, db: Session = Depends(get_db)):
    """Puts an advisor suggestion into the data. Shop-wide findings use 'section.field' or 'product:CODE.field'."""
    t, key = Target(scope=body.scope, target=body.target), body.field_key.strip()
    if body.scope == "shop":
        m = re.match(r"^product:([A-Za-z0-9-]+)\.(\w+)$", key) or None
        if m:
            p = db.scalar(select(KbProduct).where(KbProduct.code == m.group(1).upper())) or _404("product not found")
            t, key = Target(scope="product", target=str(p.id)), m.group(2)
        elif "." in key:
            sk, key = key.split(".", 1)
            t = Target(scope="section", target=sk)
        else:
            raise HTTPException(400, "Can't tell where this suggestion belongs; copy it into the form")
    row = _row(db, t)
    fd = next((f for f in _fields_for(t.scope, t.target) if f["key"] == key), None)
    data = dict(row.data or {})
    if fd is None:  # no such field: keep the advice as a note for the AI
        data["notes"] = ((data.get("notes") or "") + "\n" + body.value.strip()).strip()
    else:
        data[key] = _coerce(fd, body.value, data.get(key))
    row.data = data
    flag_modified(row, "data")
    bump_version(db)
    db.commit()
    return _out(db, t if body.scope != "shop" else Target(scope="shop"))


# ---------------- vector database build ----------------

@kb.post("/build")
def build():
    if not start_build():
        raise HTTPException(409, "A build is already running")
    return build_status()


@kb.get("/build")
def get_build():
    return build_status()
