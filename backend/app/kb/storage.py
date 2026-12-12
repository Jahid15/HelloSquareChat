"""Where uploaded files live on disk. Everything is sorted into readable folders:

data/catalog/
  products/<CODE>-<product-name>/
    _shared/                       files that show every variant
      images/  videos/  audio/  docs/
    <variant>/                     e.g. black, pink-xl
      images/front-01.jpg          files are renamed after their label once checked
      images/front-01.jpg.json     sidecar: label, caption, checks, transcript (human-readable copy)
  policies/<section>/docs/         documents attached to a policy section
  manifest.json                    written by every vector database build
"""
import hashlib
import json
import re
import shutil
from pathlib import Path

from ..config import get_settings

KIND_DIRS = {"image": "images", "video": "videos", "audio": "audio", "document": "docs"}
EXT_KIND = {
    **{e: "image" for e in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")},
    **{e: "video" for e in (".mp4", ".mov", ".mkv", ".webm", ".avi", ".3gp", ".m4v")},
    **{e: "audio" for e in (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".amr", ".flac")},
    **{e: "document" for e in (".txt", ".md", ".pdf", ".csv", ".json")},
}
MAX_BYTES = {"image": 15 << 20, "video": 300 << 20, "audio": 60 << 20, "document": 20 << 20}


def slug(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:n].strip("-") or "item"


def catalog_dir() -> Path:
    return get_settings().data_dir / "catalog"


def rel(path: Path) -> str:
    return path.resolve().relative_to(get_settings().data_dir.resolve()).as_posix()


def abs_path(relpath: str) -> Path:
    return get_settings().data_dir / relpath


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def kind_for(filename: str) -> str | None:
    return EXT_KIND.get(Path(filename).suffix.lower())


def product_dir(product) -> Path:
    return catalog_dir() / "products" / f"{product.code}-{slug(product.data.get('name', ''), 30)}"


def variant_dir_name(product, variant_id: str | None) -> str:
    if not variant_id:
        return "_shared"
    v = next((v for v in product.data.get("variants") or [] if v.get("id") == variant_id), None)
    if not v:
        return "_shared"
    return slug("-".join(str(x) for x in (v.get("options") or {}).values()) or v.get("sku", variant_id), 30)


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 1000):
        p = path.with_name(f"{path.stem}-{i}{path.suffix}")
        if not p.exists():
            return p
    raise RuntimeError("too many files with the same name")


def dest_path(product, variant_id: str | None, kind: str, original_name: str, section_key: str | None = None) -> Path:
    ext = Path(original_name).suffix.lower()
    name = slug(Path(original_name).stem, 50) + ext
    if section_key:
        base = catalog_dir() / "policies" / section_key / KIND_DIRS[kind]
    else:
        base = product_dir(product) / variant_dir_name(product, variant_id) / KIND_DIRS[kind]
    base.mkdir(parents=True, exist_ok=True)
    return _unique(base / name)


def place(media, product) -> None:
    """Move a file to the folder and name it should have now (label known, variant changed, product renamed)."""
    src = abs_path(media.path)
    if not src.exists():
        return
    stem = slug(media.label, 20) + "-" + str(media.id).zfill(3) if media.label else slug(Path(media.original_name).stem, 50)
    if media.section_key:
        base = catalog_dir() / "policies" / media.section_key / KIND_DIRS[media.kind]
    else:
        base = product_dir(product) / variant_dir_name(product, media.variant_id) / KIND_DIRS[media.kind]
    target = base / f"{stem}{src.suffix.lower()}"
    if target.resolve() == src.resolve():
        return
    base.mkdir(parents=True, exist_ok=True)
    target = _unique(target)
    old_frames = frames_dir(media)
    shutil.move(str(src), target)
    old_side = src.with_name(src.name + ".json")
    if old_side.exists():
        old_side.unlink()
    media.path = rel(target)
    if old_frames.exists():  # video frames live next to the video, in a folder named after it
        new_frames = frames_dir(media)
        shutil.move(str(old_frames), new_frames)
        media.frames = [rel(new_frames / Path(fr).name) for fr in media.frames or []]


def write_sidecar(media, product=None) -> None:
    p = abs_path(media.path)
    if not p.exists():
        return
    info = {
        "id": media.id, "original_name": media.original_name, "kind": media.kind,
        "product": product.code if product else None,
        "product_name": product.data.get("name") if product else None,
        "variant": variant_dir_name(product, media.variant_id) if product else None,
        "section": media.section_key, "label": media.label, "caption": media.caption,
        "status": media.status, "checks": media.checks, "sha256": media.sha256,
        "transcript": media.transcript_clean or media.transcript, "frames": media.frames,
    }
    p.with_name(p.name + ".json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")


def remove_files(media) -> None:
    p = abs_path(media.path)
    for f in (p, p.with_name(p.name + ".json")):
        if f.exists():
            f.unlink()
    for fr in media.frames or []:
        fp = abs_path(fr)
        if fp.exists():
            fp.unlink()
    fdir = frames_dir(media)
    if fdir.exists() and not any(fdir.iterdir()):
        fdir.rmdir()


def frames_dir(media) -> Path:
    p = abs_path(media.path)
    return p.parent / f"{p.stem}-frames"


def prune_empty(root: Path) -> None:
    """Remove folders left empty after files moved (renamed product, changed variant)."""
    if not root.exists():
        return
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(d.iterdir()):
            d.rmdir()
