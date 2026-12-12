"""Processing pipeline for uploaded product files. Runs in one background worker thread.

image    -> local checks (resolution, blur, brightness, near-duplicates, "looks like another product")
            -> Claude vision: label (front/back/in-hand/...), caption, colour, does it match the variant?
video    -> ffprobe -> key frames (used for image search) -> speech-to-text -> Claude cleanup + fact check
audio    -> speech-to-text -> Claude cleanup + fact check
document -> text extraction (txt/md/csv/json/pdf) -> Claude fact check

After processing the file is renamed after its label and moved into its product/variant folder,
with a JSON sidecar next to it (see storage.py). Status: queued -> processing -> ready | needs_attention | error.
"""
import base64
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select, update

from ..config import get_settings
from ..db import SessionLocal
from ..llm import claude
from . import storage
from .catalog import bump_version, product_text, variant_label
from .models import KbMedia, KbProduct

log = logging.getLogger(__name__)

LABELS = ["front", "back", "side", "top", "in-hand", "worn", "detail", "packaging", "box-contents", "size-chart",
          "lifestyle", "screenshot", "other"]
MIN_SIDE = 500
MIN_SHARPNESS = 40.0
DUPLICATE = 0.97

_wake = threading.Event()
_vec_cache: dict[str, np.ndarray] = {}


# ---------------- worker ----------------

def ai_enabled() -> bool:
    s = get_settings()
    return s.media_ai and s.llm_mode != "mock" and bool(s.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY"))


def media_model() -> str:
    s = get_settings()
    return s.media_model or s.claude_model


def enqueue() -> None:
    _wake.set()


def start_worker() -> None:
    with SessionLocal() as db:  # files that were mid-way when the server stopped start again
        db.execute(update(KbMedia).where(KbMedia.status == "processing").values(status="queued", stage="waiting"))
        db.commit()
    threading.Thread(target=_loop, name="kb-media", daemon=True).start()
    _wake.set()


def _loop() -> None:
    while True:
        _wake.wait(timeout=30)
        _wake.clear()
        while True:
            with SessionLocal() as db:
                mid = db.scalar(select(KbMedia.id).where(KbMedia.status == "queued").order_by(KbMedia.id).limit(1))
            if mid is None:
                break
            try:
                process(mid)
            except Exception:  # never let one bad file stop the worker
                log.exception("media %s failed", mid)


def _stage(db, m: KbMedia, text: str) -> None:
    m.stage = text
    db.commit()


def process(mid: int) -> None:
    with SessionLocal() as db:
        # claim the file atomically: the worker thread and a script may both try to take it
        claimed = db.execute(update(KbMedia).where(KbMedia.id == mid, KbMedia.status == "queued")
                             .values(status="processing")).rowcount
        db.commit()
        if not claimed:
            return
        m = db.get(KbMedia, mid)
        product = db.get(KbProduct, m.product_id) if m.product_id else None
        keep = {k: m.checks.get(k) for k in ("demo_placeholder", "manual_transcript") if (m.checks or {}).get(k)}
        checks: dict = {**keep, "warnings": []}
        _stage(db, m, "checking")
        try:
            path = storage.abs_path(m.path)
            if not path.exists():
                raise RuntimeError("file is missing on disk")
            if m.kind == "image":
                _image(db, m, product, path, checks)
            elif m.kind == "video":
                _video(db, m, product, path, checks)
            elif m.kind == "audio":
                _speech(db, m, product, path, checks)
            else:
                _document(db, m, product, path, checks)
            m.checks = checks
            m.status = "needs_attention" if checks["warnings"] else "ready"
            m.stage = None
            if product or m.section_key:
                storage.place(m, product)
        except Exception as e:
            log.exception("processing %s", m.original_name)
            checks["error"] = str(e)[:500]
            m.checks, m.status, m.stage = checks, "error", None
        storage.write_sidecar(m, product)
        bump_version(db)
        db.commit()


# ---------------- images ----------------

def _open(path: Path) -> Image.Image:
    try:
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
    except Exception as e:
        raise RuntimeError(f"can't open this picture ({e.__class__.__name__}); save it as JPG or PNG") from e
    return img.convert("RGB")


def _sharpness(img: Image.Image) -> float:
    g = img.convert("L")
    g.thumbnail((512, 512))
    a = np.asarray(g, dtype=np.float32)
    lap = 4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:]
    return float(lap.var())


def _vector(sha: str, img: Image.Image) -> np.ndarray:
    if sha not in _vec_cache:
        from ..rag.embeddings import image_embedder
        _vec_cache[sha] = image_embedder().embed([img])[0]
    return _vec_cache[sha]


def _vector_of(m: KbMedia) -> np.ndarray | None:
    try:
        return _vector(m.sha256, _open(storage.abs_path(m.path)))
    except Exception:
        return None


def local_image_checks(db, m: KbMedia, img: Image.Image, checks: dict) -> None:
    w, h = img.size
    sharp = _sharpness(img)
    bright = float(np.asarray(img.convert("L"), dtype=np.float32).mean())
    checks.update(width=w, height=h, sharpness=round(sharp, 1), brightness=round(bright, 1))
    warn = checks["warnings"]
    if min(w, h) < MIN_SIDE:
        warn.append(f"Low resolution ({w}x{h}). Use photos at least {MIN_SIDE}px on the short side.")
    if sharp < MIN_SHARPNESS:
        warn.append("Looks blurry. Customers' screenshots are matched against these photos, so use sharp ones.")
    if bright < 45:
        warn.append("Very dark photo.")
    elif bright > 235:
        warn.append("Over-exposed photo (almost white).")
    if not m.product_id:
        return
    try:
        vec = _vector(m.sha256, img)
    except Exception as e:  # embedding model not available: skip similarity checks
        checks["similarity"] = f"skipped: {e}"
        return
    others = db.scalars(select(KbMedia).where(KbMedia.kind == "image", KbMedia.id != m.id,
                                              KbMedia.status.in_(("ready", "needs_attention")))).all()
    own_best, other_best, other_pid = 0.0, 0.0, None
    for o in others:
        ov = _vector_of(o)
        if ov is None:
            continue
        sim = float(vec @ ov)
        if o.product_id == m.product_id:
            own_best = max(own_best, sim)
            if sim >= DUPLICATE:
                warn.append(f"Almost the same as '{o.original_name}'. Different angles help recognition more.")
        elif sim > other_best:
            other_best, other_pid = sim, o.product_id
    checks["similar_own"] = round(own_best, 3)
    checks["similar_other"] = round(other_best, 3)
    if other_pid and other_best > max(own_best + 0.03, 0.85):
        other = db.get(KbProduct, other_pid)
        name = other.data.get("name") if other else "another product"
        checks["looks_like"] = other.code if other else None
        warn.append(f"Looks more like {name} than this product. Is it uploaded to the right product?")


def _jpeg_b64(img: Image.Image, side: int = 1024) -> str:
    im = img.copy()
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


_IMAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": LABELS},
        "caption": {"type": "string", "description": "One factual sentence describing the photo, for search."},
        "colors": {"type": "array", "items": {"type": "string"}},
        "matches_product": {"type": "string", "enum": ["yes", "no", "unsure"]},
        "matches_variant": {"type": "string", "enum": ["yes", "no", "unsure", "not_applicable"]},
        "quality": {"type": "string", "enum": ["good", "usable", "poor"]},
        "issues": {"type": "array", "items": {"type": "string"},
                   "description": "Problems a shop owner should fix; empty if none."},
    },
    "required": ["label", "caption", "colors", "matches_product", "matches_variant", "quality", "issues"],
    "additionalProperties": False,
}

_MEDIA_SYSTEM = ("You check product photos and videos uploaded by a Bangladeshi online shop owner before they go "
                 "into the shop's AI assistant's knowledge base. Be factual and brief. Report only real problems: "
                 "wrong product or colour, unreadable, heavy watermark of another shop, misleading picture. "
                 "Write issues in simple English.")


def _context(product: KbProduct | None, variant_id: str | None) -> str:
    if not product:
        return "No product is attached to this file."
    v = next((v for v in product.data.get("variants") or [] if v.get("id") == variant_id), None)
    head = product_text(product).split("\n- Variants")[0][:2500]
    return head + ("\n\nThis file was uploaded for the variant: " + variant_label(v) if v
                   else "\n\nThis file was uploaded as shared (shows the product in general, any variant).")


def ai_image_check(m: KbMedia, product: KbProduct | None, imgs: list[Image.Image], checks: dict, video: bool = False) -> None:
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg_b64(i)}}
               for i in imgs]
    what = "These are frames from a product video" if video else "This is a product photo"
    content.append({"type": "text", "text": f"{_context(product, m.variant_id)}\n\n{what}. Check it."})
    r = claude.json_call(media_model(), _MEDIA_SYSTEM, content, _IMAGE_SCHEMA, effort="low", max_tokens=1500,
                         note=f"{'video frames' if video else 'photo'} check #{m.id}")
    checks["ai"] = r
    m.label = r["label"] if not video else (m.label or "video")
    m.caption = r["caption"]
    warn = checks["warnings"]
    if r["matches_product"] == "no":
        warn.append("AI: this does not look like the product it was uploaded to.")
    if r["matches_variant"] == "no":
        warn.append(f"AI: the colour/variant looks different (sees: {', '.join(r['colors']) or 'unknown'}).")
    if r["quality"] == "poor":
        warn.append("AI: poor quality for customers.")
    warn.extend(f"AI: {i}" for i in r["issues"][:3])


def _image(db, m, product, path, checks) -> None:
    img = _open(path)
    local_image_checks(db, m, img, checks)
    if checks.get("demo_placeholder"):
        m.label = m.label or "other"
        m.caption = m.caption or "Generated placeholder picture (demo)."
        checks["warnings"] = [w for w in checks["warnings"] if "Almost the same" not in w]
        return
    if ai_enabled():
        _stage(db, m, "AI is looking at the photo")
        try:
            ai_image_check(m, product, [img], checks)
        except Exception as e:
            checks["ai_error"] = str(e)[:300]


# ---------------- video / audio ----------------

def _ffmpeg() -> str | None:
    s = get_settings()
    return shutil.which(s.ffmpeg)


def _ffprobe() -> str | None:
    ff = _ffmpeg()
    if not ff:
        return None
    probe = Path(ff).with_name("ffprobe" + Path(ff).suffix)
    return str(probe) if probe.exists() else shutil.which("ffprobe")


def probe(path: Path) -> dict:
    fp = _ffprobe()
    if not fp:
        return {}
    out = subprocess.run([fp, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError("ffprobe could not read this file; it may be damaged")
    info = json.loads(out.stdout or b"{}")
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    return {"duration": round(float(info.get("format", {}).get("duration") or 0), 1),
            "has_audio": any(s.get("codec_type") == "audio" for s in streams),
            "width": v.get("width"), "height": v.get("height")}


def extract_frames(m: KbMedia, path: Path, duration: float, n: int = 8) -> list[Path]:
    ff = _ffmpeg()
    out_dir = storage.frames_dir(m)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    if ff and duration > 0:
        step = max(duration / n, 1.0)
        subprocess.run([ff, "-v", "error", "-y", "-i", str(path), "-vf", f"fps=1/{step:.2f},scale=720:-2",
                        "-frames:v", str(n), str(out_dir / "frame-%02d.jpg")], capture_output=True, timeout=600)
    else:
        try:
            import cv2  # local PC fallback without ffmpeg
        except ImportError:
            raise RuntimeError("ffmpeg is not installed, so video frames can't be extracted")
        cap = cv2.VideoCapture(str(path))
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        for i in range(n):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (i + 0.5) / n))
            ok, frame = cap.read()
            if ok:
                cv2.imwrite(str(out_dir / f"frame-{i + 1:02d}.jpg"), frame)
        cap.release()
    return sorted(out_dir.glob("*.jpg"))


def transcriber() -> Path | None:
    s = get_settings()
    if s.transcribe_script:
        p = Path(s.transcribe_script)
        return p if p.exists() else None
    if os.name == "nt":
        p = Path.home() / ".claude" / "skills" / "transcribe-bengali" / "scripts" / "transcribe.ps1"
        return p if p.exists() else None
    return None


def transcribe(path: Path) -> str:
    """Bengali / Banglish / English speech to text with the local Whisper large-v3 script."""
    script = transcriber()
    if not script:
        raise FileNotFoundError("no speech-to-text installed on this server")
    with tempfile.TemporaryDirectory(prefix="kb-stt-") as tmp:
        if script.suffix == ".ps1":
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                   "-InputFile", str(path), "-OutDir", tmp, "-Model", "large-v3", "-Device", "auto"]
        else:  # any script that takes <input> <outdir> and writes <outdir>/transcript.txt
            cmd = [str(script), str(path), tmp]
        for attempt in range(40):  # the GPU script runs one job at a time machine-wide; wait for our turn
            r = subprocess.run(cmd, capture_output=True, timeout=3 * 3600)
            out = (r.stdout + r.stderr).decode("utf-8", "replace")
            if "already running" in out:
                time.sleep(30)
                continue
            break
        t = Path(tmp) / "transcript.txt"
        if not t.exists():
            raise RuntimeError("speech-to-text failed: " + out.strip()[-300:])
        text = t.read_text(encoding="utf-8")
        # drop "[00:00.00 - 00:02.44]" segment timestamps: only the words are useful for search
        return "\n".join(re.sub(r"^\s*\[[^\]]*\]\s*", "", line) for line in text.splitlines()).strip()


_TEXT_SCHEMA = {
    "type": "object",
    "properties": {
        "clean_text": {"type": "string", "description": "The text corrected for obvious speech-to-text errors, "
                                                       "same language as spoken, filler words removed. Empty for documents."},
        "summary": {"type": "string", "description": "2-3 sentences in English: what this file tells a customer."},
        "facts": {"type": "array", "items": {"type": "string"},
                  "description": "Concrete product facts stated (price, battery, size, colour, warranty...)."},
        "conflicts": {"type": "array", "items": {
            "type": "object",
            "properties": {"says": {"type": "string"}, "catalogue_says": {"type": "string"}},
            "required": ["says", "catalogue_says"], "additionalProperties": False},
            "description": "Statements that contradict the catalogue entry. Empty if none."},
        "off_topic": {"type": "boolean", "description": "True if the file is not about this product/policy."},
    },
    "required": ["clean_text", "summary", "facts", "conflicts", "off_topic"],
    "additionalProperties": False,
}


def ai_text_check(m: KbMedia, product: KbProduct | None, text: str, checks: dict, is_document: bool) -> None:
    where = _context(product, m.variant_id) if product else f"Attached to the shop's '{m.section_key}' policy section."
    kind = "an uploaded document" if is_document else "the speech-to-text transcript of a product video / voice note"
    prompt = (f"{where}\n\nBelow is {kind} (file: {m.original_name}). Speech-to-text of Bangla often misspells "
              f"product names and numbers; fix those using the catalogue when it's clear. Flag real contradictions "
              f"with the catalogue (wrong price, wrong battery life...).\n\n<file_text>\n{text[:30000]}\n</file_text>")
    r = claude.json_call(media_model(), _MEDIA_SYSTEM, prompt, _TEXT_SCHEMA, effort="low", max_tokens=8000,
                         note=f"{'document' if is_document else 'transcript'} check #{m.id}")
    checks["ai"] = {k: r[k] for k in ("summary", "facts", "conflicts", "off_topic")}
    if not is_document and r["clean_text"].strip():
        m.transcript_clean = r["clean_text"].strip()
    m.caption = m.caption or r["summary"]
    for c in r["conflicts"][:5]:
        checks["warnings"].append(f"Says \"{c['says']}\" but the catalogue says \"{c['catalogue_says']}\".")
    if r["off_topic"]:
        checks["warnings"].append("AI: this file doesn't seem to be about this product.")


def _speech(db, m, product, path, checks) -> None:
    if not (checks.get("manual_transcript") and m.transcript):
        _stage(db, m, "transcribing speech (Whisper)")
        try:
            m.transcript = transcribe(path)
            m.transcript_clean = None
        except FileNotFoundError:
            checks["warnings"].append("No speech-to-text on this server. Type what is said in the transcript box.")
            return
        except Exception as e:
            checks["warnings"].append(f"Speech-to-text failed ({str(e)[:120]}). Type the transcript instead.")
            return
    if not (m.transcript or "").strip():
        checks["warnings"].append("No speech found. Add a short description of what the video shows.")
        return
    if ai_enabled():
        _stage(db, m, "AI is checking the transcript")
        try:
            ai_text_check(m, product, m.transcript, checks, is_document=False)
        except Exception as e:
            checks["ai_error"] = str(e)[:300]


def _video(db, m, product, path, checks) -> None:
    _stage(db, m, "reading video")
    info = probe(path)
    checks["video"] = info
    duration = info.get("duration") or 0
    if duration and duration > 600:
        checks["warnings"].append("Longer than 10 minutes; short demo clips (15-90 s) work best.")
    _stage(db, m, "extracting frames")
    frames = extract_frames(m, path, duration)
    m.frames = [storage.rel(f) for f in frames]
    if not frames:
        checks["warnings"].append("Couldn't extract frames from this video.")
    elif ai_enabled():
        _stage(db, m, "AI is looking at the frames")
        try:
            pick = [frames[i] for i in sorted({0, len(frames) // 2, len(frames) - 1})]
            ai_image_check(m, product, [_open(f) for f in pick], checks, video=True)
        except Exception as e:
            checks["ai_error"] = str(e)[:300]
    if info.get("has_audio", True):
        _speech(db, m, product, path, checks)


# ---------------- documents ----------------

def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages).strip()
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace").strip()


def _document(db, m, product, path, checks) -> None:
    if not (checks.get("manual_transcript") and m.transcript):
        _stage(db, m, "reading text")
        m.transcript = extract_text(path)
    if not m.transcript:
        checks["warnings"].append("No text found (a scanned PDF?). Paste the text into the transcript box.")
        return
    checks["chars"] = len(m.transcript)
    if ai_enabled():
        _stage(db, m, "AI is checking the document")
        try:
            ai_text_check(m, product, m.transcript, checks, is_document=True)
        except Exception as e:
            checks["ai_error"] = str(e)[:300]
