"""Extract key frames from product videos into data/shop/frames/<SKU>/.

Usage:  python -m scripts.extract_frames [--every 1.0] [--max 12] [--ffmpeg]

Put videos in data/shop/media/<SKU>/*.mp4. By default OpenCV samples one frame every N seconds and
drops near-duplicate frames (a customer screenshot of a Facebook video is usually one of these views).
--ffmpeg uses the ffmpeg binary instead (scene-change detection), if it is installed.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.rag.knowledge import load_shop, product_media, shop_dir  # noqa: E402


def _sharpness(frame: np.ndarray) -> float:
    return cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()


def _hist(frame: np.ndarray) -> np.ndarray:
    h = cv2.calcHist([cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)], [0, 1], None, [32, 32], [0, 180, 0, 256])
    return cv2.normalize(h, h).flatten()


def opencv_frames(video: Path, out: Path, every: float, max_frames: int) -> int:
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step = max(1, int(fps * every))
    kept, last_hist, i = 0, None, 0
    while kept < max_frames:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0 and _sharpness(frame) > 30:  # skip blurry frames
            h = _hist(frame)
            if last_hist is None or cv2.compareHist(last_hist, h, cv2.HISTCMP_CORREL) < 0.97:  # skip duplicates
                cv2.imwrite(str(out / f"{video.stem}_{i:05d}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                last_hist, kept = h, kept + 1
        i += 1
    cap.release()
    return kept


def ffmpeg_frames(video: Path, out: Path, max_frames: int) -> int:
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-y", "-i", str(video),
        "-vf", "select='gt(scene,0.25)',scale=720:-2", "-vsync", "vfr", "-frames:v", str(max_frames),
        str(out / f"{video.stem}_scene_%03d.jpg"),
    ], check=True)
    return len(list(out.glob(f"{video.stem}_scene_*.jpg")))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=float, default=1.0, help="seconds between sampled frames")
    ap.add_argument("--max", type=int, default=12, help="max frames per video")
    ap.add_argument("--ffmpeg", action="store_true")
    a = ap.parse_args()
    if a.ffmpeg and not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found on PATH")
    total = 0
    for p in load_shop()["products"]:
        _, videos = product_media(p["sku"])
        out = shop_dir() / "frames" / p["sku"]
        out.mkdir(parents=True, exist_ok=True)
        for v in videos:
            n = ffmpeg_frames(v, out, a.max) if a.ffmpeg else opencv_frames(v, out, a.every, a.max)
            print(f"{p['sku']}: {v.name} -> {n} frames")
            total += n
    print(f"done, {total} frames")


if __name__ == "__main__":
    main()
