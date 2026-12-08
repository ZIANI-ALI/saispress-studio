"""Events to cover (activities, strikes, sit-ins, press conferences...): found in the news, or added by hand.

- News: every 30 minutes Studio reads Google News searches (Fès-Meknès cities + event words, Arabic and French) and
  the RSS of regional sites. Gemini keeps only the announcements of an event still to come in the region and gives
  its title, date, time and place. Each article is read once (its link is remembered).
- Push: Web Push to the phones and PCs that turned on notifications in the Events tab. The VAPID key is made from
  BOT_PUBLISH_SECRET, so it stays the same from one GitHub Actions run to the next (no new secret needed).

State: data/_events.json (events + articles already read), data/_push.json (push subscriptions).
Both are kept between runs (studio/worker.py STATE_ITEMS).
"""
from __future__ import annotations

import base64
import email.utils
import hashlib
import html
import json
import re
import threading
import time
import traceback
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

import httpx

from .article import gemini_json

TYPES = ("event", "greve", "manif", "nadwa", "autre")
STATUSES = ("new", "cover", "done", "skip")
KEEP_DAYS = 30        # events whose date is older than this are removed
NEWS_DAYS = 3         # articles older than this are not read
BATCH = 40            # articles per Gemini call
MOROCCO = timezone(timedelta(hours=1))

CITIES = "(فاس OR مكناس OR إفران OR صفرو OR تازة OR الحاجب OR تاونات OR بولمان OR \"مولاي يعقوب\" OR \"جهة فاس مكناس\")"
CITIES_FR = "(Fès OR Fes OR Meknès OR Meknes OR Ifrane OR Sefrou OR Taza OR \"El Hajeb\" OR Taounate)"
_GN = "https://news.google.com/rss/search?q={q}+when:2d&hl={hl}&gl=MA&ceid=MA:{hl}"
SOURCES = [  # (name, url)
    ("Google News", _GN.format(q=quote_plus(CITIES + " (وقفة OR احتجاجية OR إضراب OR مسيرة OR اعتصام OR يحتجون)"), hl="ar")),
    ("Google News", _GN.format(q=quote_plus(CITIES + " (تنظم OR ينظم OR تحتضن OR يحتضن OR ندوة OR مهرجان OR ملتقى OR لقاء OR افتتاح)"), hl="ar")),
    ("Google News", _GN.format(q=quote_plus(CITIES + " (\"ندوة صحفية\" OR يوم دراسي OR معرض OR حفل OR دورة OR زيارة)"), hl="ar")),
    ("Google News", _GN.format(q=quote_plus(CITIES_FR + " (organise OR conférence OR festival OR forum OR sit-in OR grève OR salon OR rencontre)"), hl="fr")),
    ("Hespress", "https://www.hespress.com/regions/feed"),
    ("FesNews", "https://www.fesnews.media/feed"),
    ("MAP", "https://www.mapexpress.ma/ar/feed/"),
]
SOURCE_NAMES = sorted({n for n, _ in SOURCES})

PROMPT = """أنت سكرتير تحرير في جريدة "سايس بريس" المحلية (فاس ومكناس وجهة فاس مكناس، المغرب).
تاريخ اليوم: {today}.
تصلك قائمة أخبار مرقمة (المصدر، تاريخ النشر، العنوان، مقتطف). اختر فقط الأخبار التي تعلن عن حدث لم يقع بعد (اليوم أو بعده)
داخل جهة فاس مكناس (فاس، مكناس، إفران، صفرو، تازة، الحاجب، تاونات، بولمان، مولاي يعقوب...) يمكن لصحافي أن يحضره ويغطيه:
نشاط، ندوة صحفية، ندوة أو لقاء أو يوم دراسي، إضراب، وقفة أو احتجاج أو مسيرة أو اعتصام، حفل، افتتاح، مهرجان، معرض، منتدى، زيارة رسمية، دورة مجلس، مباراة مهمة...
لا تختر: الأحداث التي وقعت (تقارير بعد الحدث)، الجرائم والحوادث، الطقس، النتائج الرياضية، الأخبار الوطنية أو الدولية بلا حدث في الجهة، التهديد بالاحتجاج بلا موعد.
إذا تكرر نفس الحدث في عدة أخبار، أعطه مرة واحدة (أول رقم).
لكل حدث:
- i: رقم الخبر.
- type: event (نشاط/حفل/افتتاح/مهرجان...)، greve (إضراب)، manif (وقفة/احتجاج/مسيرة)، nadwa (ندوة صحفية أو ندوة/لقاء)، autre.
- title: عنوان قصير وواضح بالعربية (مثال: "وقفة احتجاجية لعمال النظافة أمام عمالة فاس").
- date: تاريخ الحدث YYYY-MM-DD (استعمل تاريخ النشر لفهم "غدا" أو "السبت المقبل")، أو "" إذا لم يذكر.
- time: الساعة HH:MM، أو "".
- place: المكان والمدينة، أو "".
- organizer: الجهة المنظمة، أو "".
- summary: سطر أو سطران بالعربية مما في الخبر فقط، بدون اختراع.
إذا لم يكن أي حدث: events = []."""

_EV = {"type": "OBJECT",
       "properties": {"i": {"type": "INTEGER"}, "type": {"type": "STRING", "enum": list(TYPES)},
                      "title": {"type": "STRING"}, "date": {"type": "STRING"}, "time": {"type": "STRING"},
                      "place": {"type": "STRING"}, "organizer": {"type": "STRING"}, "summary": {"type": "STRING"}},
       # all required: with fewer, Gemini leaves the rest out
       "required": ["i", "type", "title", "date", "time", "place", "organizer", "summary"],
       "propertyOrdering": ["i", "type", "title", "date", "time", "place", "organizer", "summary"]}
SCHEMA = {"type": "OBJECT", "properties": {"events": {"type": "ARRAY", "items": _EV}}, "required": ["events"]}
FIELDS = ("type", "title", "date", "time", "place", "organizer", "summary", "from", "subject", "link")


def today() -> str:
    return datetime.now(MOROCCO).date().isoformat()


class Events:
    def __init__(self, data: Path, cfg: dict, gemini_key: str, gemini_models: list[str], secret: str):
        self.file = data / "_events.json"
        self.push_file = data / "_push.json"
        self.key, self.models = gemini_key, gemini_models
        self.lock = threading.RLock()
        self.check_lock = threading.Lock()
        self.vapid = _vapid(secret, cfg.get("STUDIO_PUBLIC_URL", "").strip())

    # ── store ──
    def load(self) -> dict:
        try:
            st = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = {}
        st.setdefault("items", [])
        st.setdefault("scan", {})
        st.setdefault("seen", [])
        return st

    def save(self, st: dict) -> None:
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.file)

    def ready(self) -> bool:
        return bool(self.key)

    def listing(self) -> dict:
        with self.lock:
            st = self.load()
        m = st["scan"]
        return {"items": st["items"],
                "scan": {"ready": self.ready(), "sources": SOURCE_NAMES, "checked": m.get("checked", 0), "error": m.get("error", "")},
                "push_key": self.vapid[1] if self.vapid else ""}

    def add(self, fields: dict, source: str = "manual") -> dict:
        it = {"id": uuid.uuid4().hex[:10], "source": source, "status": "new", "created": time.time(),
              **{k: _clean(fields.get(k, ""), 500 if k in ("summary", "link") else 200) for k in FIELDS}}
        if it["type"] not in TYPES:
            it["type"] = "autre"
        it["date"] = it["date"] if _is_date(it["date"]) else ""
        it["time"] = it["time"] if re.fullmatch(r"\d{2}:\d{2}", it["time"]) else ""
        if not it["link"].startswith(("https://", "http://")):
            it["link"] = ""
        with self.lock:
            st = self.load()
            st["items"].append(it)
            self.save(st)
        return it

    def edit(self, eid: str, fields: dict) -> dict:
        with self.lock:
            st = self.load()
            it = next((x for x in st["items"] if x["id"] == eid), None)
            if not it:
                raise KeyError(eid)
            for k in ("type", "title", "date", "time", "place", "organizer", "summary"):
                if k in fields:
                    it[k] = _clean(fields[k], 500 if k == "summary" else 200)
            if "status" in fields and fields["status"] in STATUSES:
                it["status"] = fields["status"]
            if it["type"] not in TYPES:
                it["type"] = "autre"
            it["date"] = it["date"] if _is_date(it["date"]) else ""
            it["time"] = it["time"] if re.fullmatch(r"\d{2}:\d{2}", it["time"]) else ""
            self.save(st)
            return it

    def delete(self, eid: str) -> None:
        with self.lock:
            st = self.load()
            st["items"] = [x for x in st["items"] if x["id"] != eid]
            self.save(st)

    def cleanup(self) -> None:
        """Events dated more than KEEP_DAYS ago, or without a date and older than 60 days, are removed."""
        limit = (datetime.now(MOROCCO).date() - timedelta(days=KEEP_DAYS)).isoformat()
        old = time.time() - 60 * 86400
        with self.lock:
            st = self.load()
            gone = [x for x in st["items"] if (x["date"] and x["date"] < limit) or (not x["date"] and x["created"] < old)]
            if gone:
                st["items"] = [x for x in st["items"] if x not in gone]
                self.save(st)

    # ── news ──
    def check(self) -> dict:
        """Reads the sources, keeps the new events. Returns {"new": [events], "seen": articles read}."""
        if not self.ready():
            raise RuntimeError("Gemini ma mrbotch")
        with self.check_lock:
            try:
                out, err = self._check(), ""
            except Exception as e:
                traceback.print_exc()
                out, err = None, (str(e) or e.__class__.__name__)[:300]
            with self.lock:
                st = self.load()
                st["scan"].update(checked=time.time(), error=err)
                self.save(st)
            if err:
                raise RuntimeError(err)
            return out

    def _check(self) -> dict:
        with self.lock:
            seen = set(self.load()["seen"])
        arts, fails = [], []
        for name, url in SOURCES:
            try:
                arts += _feed(name, url)
            except Exception as e:
                fails.append(f"{name}: {e.__class__.__name__}")
        if fails and not arts:
            raise RuntimeError("Sources ma jawbouch (" + ", ".join(fails[:3]) + ")")
        limit = time.time() - NEWS_DAYS * 86400
        fresh, titles = [], set()
        for a in arts:
            norm = re.sub(r"\W+", "", a["title"])
            if a["key"] in seen or a["when"] < limit or norm in titles:
                continue
            titles.add(norm)
            fresh.append(a)
        new = []
        for k in range(0, len(fresh), BATCH):
            part = fresh[k:k + BATCH]
            new += self._read(part)
            with self.lock:  # saved after each batch: a stop in the middle does not read them twice
                st = self.load()
                st["seen"] = (st["seen"] + [a["key"] for a in part])[-6000:]
                self.save(st)
        return {"new": new, "seen": len(fresh)}

    def _read(self, arts: list[dict]) -> list[dict]:
        lines = []
        for n, a in enumerate(arts):
            when = datetime.fromtimestamp(a["when"], MOROCCO).strftime("%Y-%m-%d")
            lines.append(f"{n}. [{a['source']}، {when}] {a['title']}" + (f" — {a['text'][:400]}" if a["text"] else ""))
        out = gemini_json(self.key, self.models, PROMPT.format(today=today()), [{"text": "\n".join(lines)}], SCHEMA,
                          temperature=0.1, timeout=150)
        new, now = [], today()
        for e in out.get("events") or []:
            try:
                a = arts[int(e.get("i"))]
            except (TypeError, ValueError, IndexError):
                continue
            f = {**{k: str(e.get(k, "") or "") for k in ("type", "title", "date", "time", "place", "organizer", "summary")},
                 "from": a["source"], "subject": a["title"], "link": a["link"]}
            if not f["title"].strip() or (_is_date(f["date"]) and f["date"] < now) or self._duplicate(f):
                continue
            new.append(self.add(f, "web"))
        return new

    def _duplicate(self, f: dict) -> bool:
        """Same invitation sent twice: same date and same title words."""
        words = set(re.findall(r"\w{3,}", f["title"]))
        with self.lock:
            items = self.load()["items"]
        for x in items:
            if x["date"] == f["date"] and words:
                w = set(re.findall(r"\w{3,}", x["title"]))
                if len(words & w) >= 0.7 * min(len(words), len(w) or 1):
                    return True
        return False

    # ── push ──
    def subs(self) -> list[dict]:
        try:
            return json.loads(self.push_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def subscribe(self, sub: dict) -> None:
        if not (isinstance(sub, dict) and str(sub.get("endpoint", "")).startswith("https://")
                and isinstance(sub.get("keys"), dict) and sub["keys"].get("p256dh") and sub["keys"].get("auth")):
            raise ValueError("subscription")
        with self.lock:
            subs = [s for s in self.subs() if s["endpoint"] != sub["endpoint"]]
            subs.append({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]},
                         "created": time.time()})
            self.push_file.write_text(json.dumps(subs[-200:]), encoding="utf-8")

    def unsubscribe(self, endpoint: str) -> None:
        with self.lock:
            self.push_file.write_text(json.dumps([s for s in self.subs() if s["endpoint"] != endpoint]), encoding="utf-8")

    def notify(self, title: str, body: str, skip: str = "", only: str = "", url: str = "/?tab=events") -> int:
        """Sends a push to every subscription (or only one). Returns how many got it. Dead ones are removed."""
        if not self.vapid:
            return 0
        from pywebpush import WebPushException, webpush
        payload = json.dumps({"title": title[:120], "body": body[:300], "url": url}, ensure_ascii=False)
        sent, dead = 0, []
        for s in self.subs():
            if s["endpoint"] == skip or (only and s["endpoint"] != only):
                continue
            try:
                webpush(s, payload, vapid_private_key=self.vapid[0], vapid_claims={"sub": self.vapid[2]}, ttl=12 * 3600, timeout=20)
                sent += 1
            except WebPushException as e:
                code = getattr(e.response, "status_code", 0)
                if code in (404, 410):
                    dead.append(s["endpoint"])
                else:
                    print("push:", code, str(e)[:200], flush=True)
            except Exception as e:
                print("push:", e.__class__.__name__, flush=True)
        for ep in dead:
            self.unsubscribe(ep)
        return sent

    def notify_event(self, it: dict, skip: str = "") -> int:
        when = " ".join(x for x in (it.get("date", ""), it.get("time", "")) if x)
        body = " · ".join(x for x in (when, it.get("place", "")) if x) or it.get("summary", "")[:150]
        return self.notify("📅 " + it["title"], body, skip=skip)


def _vapid(secret: str, public_url: str):
    """(Vapid key, public key for the browser, sub claim) made from the secret, or None without it."""
    secret = secret.strip()
    if len(secret) < 16:
        return None
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from py_vapid import Vapid02
    except ImportError:
        return None
    n = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551  # order of P-256
    d = int.from_bytes(hashlib.sha256(("studio-vapid|" + secret).encode()).digest(), "big") % (n - 1) + 1
    key = ec.derive_private_key(d, ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    sub = public_url if public_url.startswith("https://") else "https://saispress.com"
    return Vapid02(private_key=key), base64.urlsafe_b64encode(pub).decode().rstrip("="), sub


def _feed(name: str, url: str) -> list[dict]:
    """Items of an RSS feed: title, link, source, when (timestamp), text."""
    r = httpx.get(url, timeout=25, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (SaisPress Studio)"})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        title = html.unescape((it.findtext("title") or "").strip())
        link = (it.findtext("link") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):  # Google News: "title - outlet"
            title = title[: -len(src) - 3].strip()
        try:
            when = email.utils.parsedate_to_datetime(it.findtext("pubDate") or "").timestamp()
        except (TypeError, ValueError):
            when = time.time()
        text = it.findtext("description") or ""
        text = "" if "news.google.com" in url else re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()
        if title and link:
            out.append({"title": title[:300], "link": link, "source": src or name, "when": when, "text": text,
                        "key": hashlib.sha1(link.encode()).hexdigest()[:16]})
    return out


def _clean(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _is_date(s: str) -> bool:
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False
