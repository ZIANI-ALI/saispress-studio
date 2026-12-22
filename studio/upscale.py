"""AI upscale (Real-ESRGAN general-x4v3, BSD-3) on CPU, in tiles.

Same engine and method as ai_upscale() in saispresse-news-bot/bot.py.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np
from PIL import Image

MODEL = Path(__file__).resolve().parent.parent / "vendor" / "news_bot" / "models" / "realesr-general-x4v3.onnx"
MAX_INPUT_PIXELS = 2_000_000  # above this the photo is already big enough; x4 would need too much RAM

_session = None
_lock = threading.Lock()


def _get_session():
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            _session = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
    return _session


def ai_x4(img: Image.Image, progress=None, tile: int = 256, pad: int = 10) -> Image.Image:
    sess = _get_session()
    a = np.asarray(img.convert("RGB"), dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
    _, _, h, w = a.shape
    out = np.empty((h * 4, w * 4, 3), np.uint8)  # bytes at once: much less RAM than floats for the whole photo
    tiles = [(y, x) for y in range(0, h, tile) for x in range(0, w, tile)]
    for i, (y, x) in enumerate(tiles):
        y0, x0 = max(y - pad, 0), max(x - pad, 0)
        y1, x1 = min(y + tile + pad, h), min(x + tile + pad, w)
        r = sess.run(None, {"x": a[:, :, y0:y1, x0:x1]})[0]
        th, tw = min(tile, h - y), min(tile, w - x)
        part = r[0, :, (y - y0) * 4:(y - y0 + th) * 4, (x - x0) * 4:(x - x0 + tw) * 4].transpose(1, 2, 0)
        out[y * 4:(y + th) * 4, x * 4:(x + tw) * 4] = np.clip(part, 0, 1) * 255 + 0.5
        if progress:
            progress((i + 1) / len(tiles))
    return Image.fromarray(out)


def upscale(img: Image.Image, scale: int = 2, natural: bool = True, progress=None) -> Image.Image:
    """scale 2 or 4. natural: mix 20% Lanczos back in so faces don't look plastic (same as the news bot)."""
    img = img.convert("RGB")
    if img.width * img.height > MAX_INPUT_PIXELS:
        raise ValueError(f"Sora deja kbira ({img.width}×{img.height}). Upscale ghir l tsawer sghar (< 2 MP).")
    big = ai_x4(img, progress)
    if natural:
        big = Image.blend(img.resize(big.size, Image.LANCZOS), big, 0.8)
    if scale == 2:
        big = big.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return big
