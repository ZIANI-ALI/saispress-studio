"""Cover tab: the team's own photo under the news bot's cover design (vendor/news_bot/cover.py).

The title font and its size come from the bot (auto-fit to the length of the title).
The user picks the photo framing (focus + zoom) and where the logo goes.
"""
import threading
from io import BytesIO

from PIL import Image

from . import social  # noqa: F401  (puts vendor/news_bot on sys.path)
import cover  # noqa: E402

W, H = cover.W, cover.H
LOGO_H = 70
_lock = threading.Lock()  # cover._logo is swapped while drawing


def logo_size() -> tuple[int, int]:
    lg = cover._logo(LOGO_H)
    return lg.width, lg.height


def default_logo(layout: str) -> tuple[int, int]:
    """Same place as in the bot: top right."""
    lw, _ = logo_size()
    return (W - lw - 65, 62) if layout == "D" else (W - lw - 50, 48)


def suggest_layout(w: int, h: int) -> str:
    """D (photo on the whole post) only for a tall, sharp photo, like the bot."""
    return cover.choose_layout((w, h), False, 2)


def _crop(fx: float, fy: float, zoom: float, slack: list):
    def crop(img: Image.Image, size: tuple[int, int]) -> Image.Image:
        w, h = size
        s = max(w / img.width, h / img.height) * zoom
        rw, rh = max(w, round(img.width * s)), max(h, round(img.height * s))
        big = img.resize((rw, rh), Image.LANCZOS)
        left, top = round((rw - w) * fx), round((rh - h) * fy)
        slack[:] = [rw - w, rh - h]
        return big.crop((left, top, left + w, top + h))
    return crop


def render(img: Image.Image, title: str, category: str, layout: str, urgent: bool, stock: bool,
           fx: float, fy: float, zoom: float, logo: tuple[int, int] | None) -> tuple[Image.Image, list]:
    """Post 1080x1350. logo None: no logo (the page shows it on top, to drag it)."""
    title = cover.clean_title(title)
    category = cover.clean_title(category)[:20]
    fx, fy, zoom = min(1, max(0, fx)), min(1, max(0, fy)), min(3, max(1, zoom))
    slack: list = [0, 0]
    crop = _crop(fx, fy, zoom, slack)
    with _lock:
        orig = cover._logo
        cover._logo = lambda h: Image.new("RGBA", orig(h).size, (0, 0, 0, 0))
        try:
            if layout == "D" and not urgent:
                im = cover.layout_d(img, title, category, crop, stock)
            else:
                im = cover.layout_a(img, title, category, crop, stock, urgent=urgent)
        finally:
            cover._logo = orig
    if logo is not None:
        lg = cover._logo(LOGO_H)
        x = min(W - lg.width, max(0, int(logo[0])))
        y = min(H - lg.height, max(0, int(logo[1])))
        im.alpha_composite(lg, (x, y))
    return im, slack


def story(img: Image.Image, title: str, category: str, urgent: bool, stock: bool,
          fx: float, fy: float, zoom: float) -> bytes:
    """Story 9:16 of the same photo and title (bot design, logo in its place)."""
    slack: list = [0, 0]
    return cover.make_story(img, title, category, _crop(min(1, max(0, fx)), min(1, max(0, fy)),
                                                        min(3, max(1, zoom)), slack), stock, urgent)


def jpeg(im: Image.Image, small: bool) -> bytes:
    im = im.convert("RGB")
    if small:
        im = im.resize((540, 675), Image.LANCZOS)
    out = BytesIO()
    im.save(out, "JPEG", quality=82 if small else 95, optimize=not small, subsampling=0 if not small else 2)
    return out.getvalue()
