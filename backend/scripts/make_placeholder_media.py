"""Draw simple placeholder product pictures so the pipeline runs before real photos exist.

Usage:  python -m scripts.make_placeholder_media
Writes data/shop/media/<SKU>/placeholder_*.jpg (reference set) and
data/eval/images/<SKU>/placeholder_*.jpg (a separate test set with other angles/backgrounds).
Delete these once real product photos and videos are added.
"""
import random
import zlib
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402

W = H = 512


def earbuds(d, c, rnd):
    case = "white" if c == 0 else (30, 30, 30)
    d.rounded_rectangle([140, 200, 372, 380], 80, fill=case, outline=(120, 120, 120), width=4)
    for x in (190, 300):
        d.ellipse([x - 30, 150, x + 30, 210], fill=case, outline=(120, 120, 120), width=3)
        d.rounded_rectangle([x - 10, 200, x + 10, 270], 8, fill=case, outline=(120, 120, 120), width=2)
    d.ellipse([248, 330, 264, 346], fill=(0, 200, 0))


def watch(d, c, rnd):
    strap = [(20, 20, 20), (240, 150, 180), (190, 190, 195)][c]
    d.rectangle([206, 40, 306, 472], fill=strap)
    d.rounded_rectangle([160, 140, 352, 372], 40, fill=(15, 15, 15), outline=(90, 90, 90), width=6)
    d.rounded_rectangle([182, 162, 330, 350], 28, fill=(10, 40, 90))
    d.text((215, 230), "10:08", fill="white")
    d.arc([200, 280, 312, 340], 180, 360, fill=(255, 80, 80), width=6)
    d.rectangle([352, 230, 366, 270], fill=(90, 90, 90))


def powerbank(d, c, rnd):
    body = (25, 25, 25) if c == 0 else (235, 235, 235)
    d.rounded_rectangle([120, 90, 392, 430], 30, fill=body, outline=(80, 80, 80), width=4)
    d.rectangle([200, 150, 312, 200], fill=(0, 0, 0))
    d.text((228, 165), "87%", fill=(0, 230, 255))
    for x in (170, 240, 310):
        d.rectangle([x, 92, x + 30, 104], fill=(160, 160, 160))


def fan(d, c, rnd):
    col = [(150, 230, 200), (250, 180, 200), (245, 245, 245)][c]
    d.rectangle([240, 330, 272, 420], fill=col)
    d.ellipse([170, 400, 342, 450], fill=col)
    d.ellipse([110, 90, 402, 382], fill=col, outline=(120, 120, 120), width=6)
    for a in range(0, 360, 72):
        d.pieslice([150, 130, 362, 342], a, a + 40, fill="white")
    d.ellipse([236, 216, 276, 256], fill=col)
    for r in (60, 100, 140):
        d.ellipse([256 - r, 236 - r, 256 + r, 236 + r], outline=(140, 140, 140), width=2)


def speaker(d, c, rnd):
    col = [(30, 30, 30), (30, 70, 160), (170, 30, 40)][c]
    d.rounded_rectangle([90, 170, 422, 360], 90, fill=col)
    for i in range(110, 410, 12):
        d.line([i, 180, i, 350], fill=tuple(min(255, v + 25) for v in col), width=2)
    for x0 in (70, 382):
        d.ellipse([x0, 170, x0 + 60, 360], fill=(40, 40, 40), outline=(255, 0, 200), width=6)
    d.arc([150, 110, 362, 230], 180, 360, fill=(20, 20, 20), width=10)


DRAW = {"HS-EB01": (earbuds, 2), "HS-SW02": (watch, 3), "HS-PB03": (powerbank, 2), "HS-FN04": (fan, 3), "HS-SP05": (speaker, 3)}


def render(sku: str, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    bg = tuple(rnd.randint(170, 250) for _ in range(3))
    im = Image.new("RGB", (W, H), bg)
    fn, ncol = DRAW[sku]
    fn(ImageDraw.Draw(im), rnd.randrange(ncol), rnd)
    im = im.rotate(rnd.uniform(-25, 25), fillcolor=bg)
    s = rnd.uniform(0.75, 1.1)
    im = im.resize((int(W * s), int(H * s)))
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im, ((W - im.width) // 2 + rnd.randint(-30, 30), (H - im.height) // 2 + rnd.randint(-30, 30)))
    if rnd.random() < 0.4:
        canvas = canvas.filter(ImageFilter.GaussianBlur(rnd.uniform(0.5, 1.5)))
    return canvas


def main() -> None:
    data = get_settings().data_dir
    for sku in DRAW:
        for split, folder, seeds in (("ref", data / "shop" / "media" / sku, range(6)),
                                     ("test", data / "eval" / "images" / sku, range(100, 104))):
            folder.mkdir(parents=True, exist_ok=True)
            for s in seeds:
                render(sku, zlib.crc32(f"{sku}-{s}".encode())).save(folder / f"placeholder_{split}_{s}.jpg", quality=90)
    print("placeholder media written")


if __name__ == "__main__":
    main()
