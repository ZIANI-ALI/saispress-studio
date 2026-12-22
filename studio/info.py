"""Info: the news our presenter will tell on camera (a daily news show in Darija, like the big Moroccan news pages).

- Every 10 minutes Studio reads the RSS of Moroccan news sites and Google News (Morocco + Fès-Meknès).
- Gemini picks the stories that work for the show (strong, new, that people talk about) and gives each a score.
  The same story seen in another outlet adds a source to the story already kept, it does not make a new one.
- For each new story Studio reads the article pages and Gemini writes the presenter's sheet: titles in
  Arabic / French / English, the hook, the Darija script, the key facts, the context, what is not confirmed.
- Stories with a high score go to the phones (Web Push, the same subscriptions as the Events tab).
- A story can also be added by hand from a link or a pasted text.

State: data/_info.json (stories + articles already read). Kept between runs (studio/worker.py STATE_ITEMS).
"""
from __future__ import annotations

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urlparse

from . import net
from .article import gemini_json

MOROCCO = timezone(timedelta(hours=1))


def _feed(name: str, url: str) -> list[dict]:
    """Items of an RSS feed: title, link, source, when (timestamp), text."""
    r = net.get(url, timeout=25, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (SaisPress Studio)"})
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


STATUSES = ("new", "pick", "done", "skip")
SCOPES = ("fes", "maroc", "monde")
CATS = ("politique", "societe", "faits", "economie", "sport", "monde", "autre")
KEEP_HOURS = 72       # stories older than this are removed (except those picked for the show)
NEWS_HOURS = 24       # articles older than this are not read
BATCH = 60            # articles per Gemini call
MIN_SCORE = 8         # under this, a story is not kept (7 for Fès-Meknès)
PUSH_SCORE = 9        # from this, the story goes to the phones
WRITE_MAX = 12        # sheets written per scan (the rest wait for the next scan)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}

_GN = "https://news.google.com/rss/search?q={q}+when:1d&hl={hl}&gl=MA&ceid=MA:{hl}"
SOURCES = [  # (name, url): checked from the PC on 2026-12-06
    ("Hespress", "https://www.hespress.com/feed"),
    ("Hespress FR", "https://fr.hespress.com/feed"),
    ("MAP", "https://www.mapexpress.ma/ar/feed/"),
    ("Madar21", "https://madar21.com/feed"),
    ("Barlamane", "https://www.barlamane.com/feed"),
    ("Hibapress", "https://ar.hibapress.com/feed"),
    ("Kifache", "https://www.kifache.com/feed"),
    ("Febrayer", "https://www.febrayer.com/feed"),
    ("Assabah", "https://assabah.ma/feed"),
    ("Lakome", "https://lakome2.com/feed"),
    ("FesNews", "https://www.fesnews.media/feed"),
    ("Google News", "https://news.google.com/rss?hl=ar&gl=MA&ceid=MA:ar"),
    ("Google News", "https://news.google.com/rss?hl=fr&gl=MA&ceid=MA:fr"),
    ("Google News", _GN.format(q=quote_plus("(فاس OR مكناس OR إفران OR صفرو OR تازة OR تاونات OR الحاجب)"), hl="ar")),
    ("Google News", _GN.format(q=quote_plus("المغرب (عاجل OR الحكومة OR البرلمان OR الأمن OR المنتخب OR أسعار)"), hl="ar")),
]
SOURCE_NAMES = sorted({n for n, _ in SOURCES})

PICK = """أنت رئيس تحرير برنامج أخبار يومي على إنستغرام لجريدة "سايس بريس" (فاس، المغرب).
مقدم البرنامج شاب يحكي الأخبار بالدارجة أمام الكاميرا في فيديو قصير (30 إلى 60 ثانية)، بأسلوب الصفحات المغربية الكبيرة:
خبر قوي، واضح، يهم المغاربة ويتحدثون عنه، مع المصادر.
تاريخ ومكان الآن: {now} (توقيت المغرب).
تصلك قائمة أخبار مرقمة (المصدر، ساعة النشر، العنوان، مقتطف)، ثم قائمة القصص التي احتفظنا بها من قبل (id: العنوان).
اجمع الأخبار التي تحكي نفس القصة، واختر القصص الصالحة للبرنامج:
- قرارات الحكومة والبرلمان والقوانين التي تمس حياة الناس، الأسعار والضرائب والأجور، التعليم والصحة والنقل.
- قضايا الأمن والجرائم الكبيرة والمحاكمات التي يتابعها الرأي العام، الحوادث الكبيرة.
- علاقات المغرب الخارجية والصحراء والجزائر، المنتخب والكرة حين يكون الخبر كبيرا، المغاربة في الخارج.
- الجدل على مواقع التواصل، الأرقام المفاجئة، أخبار فاس ومكناس والجهة إذا كانت مهمة.
- الأخبار الدولية فقط إذا كانت كبيرة جدا أو تمس المغرب.
لا تختر: البلاغات الروتينية، الأنشطة البروتوكولية، المقالات التحليلية والآراء، الإعلانات، أخبار المشاهير التافهة، النتائج الرياضية العادية، الطقس العادي.
لكل قصة:
- items: أرقام الأخبار التي تحكيها (رقم واحد أو أكثر).
- match: id القصة القديمة إذا كانت نفس القصة (نفس الحدث بالضبط)، وإلا "".
- score: من 1 إلى 10، قوة الخبر للبرنامج (10 = الكل سيتحدث عنه اليوم). احتفظ فقط بما يستحق 8 فما فوق (7 لأخبار جهة فاس مكناس)، إلا إذا كان match.
- scope: fes (جهة فاس مكناس)، maroc، monde.
- cat: politique، societe، faits (أمن وجرائم وحوادث)، economie، sport، monde، autre.
- title: عنوان قصير بالعربية.
إذا لم يكن أي خبر صالح: stories = []."""

_ST = {"type": "OBJECT",
       "properties": {"items": {"type": "ARRAY", "items": {"type": "INTEGER"}}, "match": {"type": "STRING"},
                      "score": {"type": "INTEGER"}, "scope": {"type": "STRING", "enum": list(SCOPES)},
                      "cat": {"type": "STRING", "enum": list(CATS)}, "title": {"type": "STRING"}},
       # all required: with fewer, Gemini leaves the rest out
       "required": ["items", "match", "score", "scope", "cat", "title"],
       "propertyOrdering": ["items", "match", "score", "scope", "cat", "title"]}
PICK_SCHEMA = {"type": "OBJECT", "properties": {"stories": {"type": "ARRAY", "items": _ST}}, "required": ["stories"]}

WRITE = """نتا كاتب سكربتات إخبارية محترف لفيديوهات قصيرة (Reels / TikTok) كتتصور مباشرة قدام الكاميرا (Facecam)
بلا تصاور وبلا مونتاج معقد، بإيقاع سريع ومباشر بأسلوب "HugoDécrypte"، لجريدة "سايس بريس" (فاس).
تاريخ الآن: {now}. كتوصلك نصوص الخبر من مصدر ولا كثر (كل نص قدامو [اسم المنبر، التاريخ]).

1. التدقيق (إجباري):
- خدم غير بالمعلومات اللي فالنصوص، وما تخترع حتى تفصيل من راسك. قارن بين المصادر: الأرقام، التواريخ، المدن،
  الصفات القانونية، وشنو اللي جديد مقارنة بالقديم. إيلا تختالفو فشي رقم ولا معلومة، قولها فـ unclear.
- فالملفات القضائية: احترم قرينة البراءة، فرّق مزيان بين "خاضع للتحقيق / متهم" و"مدان"، وبيّن واش الحكم ابتدائي
  (قابل للاستئناف) ولا نهائي.
- إيلا كانت شي معلومة ناقصة ولا ما مأكداش، قولها بصراحة فـ unclear. تجاهل تعليقات القراء إيلا كانو فالنص.
- إيلا كان النص قليل (عنوان بوحدو مثلا)، كتب سكربت قصير غير باللي كاين، وقول فـ unclear بلي التفاصيل ناقصة.

2. شكل السكربت (script):
- دارجة مغربية نقية ومهنية مكتوبة بالحروف العربية (بلا لاتينية إلا فسميات خاصة ضرورية)، بحال شي شاب مغربي كيهضر
  قدام الكاميرا. ممنوع نسخ جمل الفصحى من المقال ("شهد الإقليم"، "خلف الحادث"، "في حين"، "حيث"): عاود قولها بالدارجة.
  الأسماء الرسمية والأرقام كيبقاو كيف ما هوما.
- المدة: بين 50 و55 ثانية فالقراءة: السكربت كامل خاصو يكون بين 130 و150 كلمة (ماشي أقل من 130).
- مقسم مقطع بمقطع، من 5 حتى 6 مقاطع، كل مقطع فسطر بوحدو كيبدا بـ "المقطع 1:"، "المقطع 2:"...

3. قواعد الـ Hook والكتابة:
- المقطع 1 (الـ Hook): قصير، خفيف فالنطق، وما كيتلفش. كيبدا مباشرة بأقوى رقم، واقعة، ولا سؤال صادم، وكيتختم بسؤال
  خفيف كيشعل الفضول بحال "أشنو واقع؟" ولا "شنو القصة بالضبط؟".
- ممنوع المقدمات الطويلة بحال "خبر جديد..."، وممنوع تماما: "والنتيجة؟"، "والحكم؟"، "ردوا بالكم".
- نسب المعلومات للمصادر ديالها وسط الكلام بطريقة خفيفة ما كتثقلش الإيقاع ("حسب جريدة..."، "وفق بلاغ...").
- الخاتمة: قصيرة ومباشرة، كتربط المتابع بسؤال للنقاش ولا بمتابعة مستجدات الملف، وكتسالي بـ "تهلاو!".

عطيني:
- title_ar: عنوان الخبر بالعربية الفصحى، جملة وحدة واضحة فيها الأهم (شكون؟ شنو؟ فين؟ رقم إيلا كان).
- title_fr: نفس العنوان بالفرنسية.
- title_en: نفس العنوان بالإنجليزية.
- hook: نص المقطع 1 بوحدو (بلا "المقطع 1:").
- script: السكربت النهائي كامل، مقسم وجاهز للتصوير.
- facts: خلاصة قصيرة للمعطيات المؤكدة، من 3 حتى 7 نقط قصيرة.
- context: سطر ولا جوج: الخلفية وعلاش الخبر كيهم المغاربة.
- unclear: النقط اللي خاصها تحقق قبل التصوير (اللي ما مأكداش، اللي كتختالف فيه المصادر، اللي ناقص)، ولا "".
- official: الجهة الرسمية اللي علنات الخبر (وزارة، بلاغ، محكمة...) إيلا تذكرات، ولا ""."""

WRITE_SCHEMA = {"type": "OBJECT",
                "properties": {k: {"type": "STRING"} if k != "facts" else {"type": "ARRAY", "items": {"type": "STRING"}}
                               for k in ("title_ar", "title_fr", "title_en", "hook", "script", "facts", "context", "unclear", "official")},
                "required": ["title_ar", "title_fr", "title_en", "hook", "script", "facts", "context", "unclear", "official"],
                "propertyOrdering": ["title_ar", "title_fr", "title_en", "hook", "script", "facts", "context", "unclear", "official"]}
SHEET = ("title_ar", "title_fr", "title_en", "hook", "script", "context", "unclear", "official")


def now_str() -> str:
    return datetime.now(MOROCCO).strftime("%Y-%m-%d %H:%M")


class Info:
    def __init__(self, data, gemini_key: str, gemini_models: list[str], notify=None):
        self.file = data / "_info.json"
        self.key, self.models = gemini_key, gemini_models
        self.notify = notify  # notify(title, body, url=...) -> int, from Events (same phones)
        self.lock = threading.RLock()
        self.check_lock = threading.Lock()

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
        net.write_atomic(self.file, json.dumps(st, ensure_ascii=False))

    def ready(self) -> bool:
        return bool(self.key)

    def listing(self) -> dict:
        with self.lock:
            st = self.load()
        m = st["scan"]
        for it in st["items"]:  # article texts are for Gemini only, the page does not show them
            it.pop("note", None)
            for s in it["sources"]:
                s.pop("text", None)
        return {"items": st["items"],
                "scan": {"ready": self.ready(), "sources": SOURCE_NAMES, "checked": m.get("checked", 0), "error": m.get("error", "")}}

    def _get(self, st: dict, iid: str) -> dict:
        it = next((x for x in st["items"] if x["id"] == iid), None)
        if not it:
            raise KeyError(iid)
        return it

    def edit(self, iid: str, fields: dict) -> dict:
        with self.lock:
            st = self.load()
            it = self._get(st, iid)
            for k in SHEET:
                if k in fields:
                    it[k] = _clean(fields[k], 3000 if k == "script" else 600, keep_lines=k == "script")
            if "script" in fields:
                it["edited"] = True  # never overwritten by an automatic rewrite
            if "facts" in fields:
                it["facts"] = [f for f in (_clean(x, 300) for x in str(fields["facts"]).split("\n")) if f][:10]
            if fields.get("status") in STATUSES:
                it["status"] = fields["status"]
                it["status_at"] = time.time()
            self.save(st)
            return it

    def delete(self, iid: str) -> None:
        with self.lock:
            st = self.load()
            st["items"] = [x for x in st["items"] if x["id"] != iid]
            self.save(st)

    def cleanup(self) -> None:
        limit = time.time() - KEEP_HOURS * 3600
        with self.lock:
            st = self.load()
            keep = [x for x in st["items"] if x["status"] == "pick" or x["created"] >= limit]
            if len(keep) != len(st["items"]):
                st["items"] = keep
                self.save(st)

    # ── news ──
    def check(self) -> dict:
        """Reads the sources, keeps and writes the new stories. Returns {"new": [stories], "seen": articles read}."""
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
        with ThreadPoolExecutor(8) as ex:
            jobs = [(name, ex.submit(_feed, name, url)) for name, url in SOURCES]
        for name, job in jobs:  # same order as SOURCES
            try:
                arts += job.result()
            except Exception as e:
                fails.append(f"{name}: {e.__class__.__name__}")
        if fails and not arts:
            raise RuntimeError("Sources ma jawbouch (" + ", ".join(fails[:3]) + ")")
        limit = time.time() - NEWS_HOURS * 3600
        fresh, titles = [], set()
        for a in sorted(arts, key=lambda a: -a["when"]):
            norm = re.sub(r"\W+", "", a["title"])
            if a["key"] in seen or a["when"] < limit or norm in titles:
                continue
            titles.add(norm)
            fresh.append(a)
        new = []
        for k in range(0, len(fresh), BATCH):
            part = fresh[k:k + BATCH]
            new += self._pick(part)
            with self.lock:  # saved after each batch: a stop in the middle does not read them twice
                st = self.load()
                st["seen"] = (st["seen"] + [a["key"] for a in part])[-8000:]
                self.save(st)
        with self.lock:  # new ones first, then those left from the last scans, strongest first
            todo = [x for x in self.load()["items"] if x["status"] not in ("skip", "done")
                    and (not x["written"] or (x.get("stale") and not x.get("edited")))]
        ids = {x["id"] for x in new}
        todo.sort(key=lambda x: (x["id"] not in ids, not x.get("stale"), -x["score"], -x["created"]))
        updated = 0
        for it in todo[:WRITE_MAX]:
            try:
                self.write(it["id"])
                updated += bool(it.get("stale"))
            except Exception as e:
                print("info write:", e, flush=True)
        with self.lock:
            items = {x["id"]: x for x in self.load()["items"]}
        return {"new": [items[x["id"]] for x in new if x["id"] in items], "seen": len(fresh), "updated": updated}

    def _pick(self, arts: list[dict]) -> list[dict]:
        lines = []
        for n, a in enumerate(arts):
            when = datetime.fromtimestamp(a["when"], MOROCCO).strftime("%d/%m %H:%M")
            lines.append(f"{n}. [{a['source']}، {when}] {a['title']}" + (f" — {a['text'][:300]}" if a["text"] else ""))
        with self.lock:
            old = [x for x in self.load()["items"] if x["created"] > time.time() - 48 * 3600]
        known = "\n".join(f"{x['id']}: {x['title_ar'] or x['title']}" for x in old[-80:]) or "(لا شيء)"
        out = gemini_json(self.key, self.models, PICK.format(now=now_str()),
                          [{"text": "الأخبار:\n" + "\n".join(lines) + "\n\nالقصص المحفوظة:\n" + known}], PICK_SCHEMA,
                          temperature=0.1, timeout=150)
        new = []
        for s in out.get("stories") or []:
            srcs = []
            for i in s.get("items") or []:
                try:
                    a = arts[int(i)]
                except (TypeError, ValueError, IndexError):
                    continue
                srcs.append({"name": _name(a), "title": a["title"], "link": a["link"], "when": a["when"], "text": a["text"][:600]})
            if not srcs:
                continue
            match = str(s.get("match") or "").strip()
            if match and self._add_sources(match, srcs):
                continue
            try:
                score = max(1, min(10, int(s.get("score") or 0)))
            except (TypeError, ValueError):
                score = 0
            if score < MIN_SCORE - (s.get("scope") == "fes") or not str(s.get("title") or "").strip():
                continue
            dup = self._similar(str(s["title"]))
            if dup and self._add_sources(dup, srcs):
                continue
            new.append(self._new(str(s["title"]), srcs, score, s.get("scope"), s.get("cat"), "web"))
        return new

    def _new(self, title: str, srcs: list[dict], score: int, scope, cat, source: str) -> dict:
        it = {"id": uuid.uuid4().hex[:10], "source": source, "status": "new", "created": time.time(),
              "first": min(x["when"] for x in srcs), "title": _clean(title, 300), "score": score,
              "scope": scope if scope in SCOPES else "maroc", "cat": cat if cat in CATS else "autre",
              "sources": srcs[:12], "written": False, "facts": [], **{k: "" for k in SHEET}}
        with self.lock:
            st = self.load()
            st["items"].append(it)
            self.save(st)
        return it

    def _add_sources(self, iid: str, srcs: list[dict]) -> bool:
        with self.lock:
            st = self.load()
            try:
                it = self._get(st, iid)
            except KeyError:
                return False
            links = {x["link"] for x in it["sources"]}
            added = 0
            for s in srcs:
                if s["link"] not in links:
                    it["sources"].append(s)
                    links.add(s["link"])
                    added += 1
            it["sources"] = sorted(it["sources"], key=lambda x: -x["when"])[:12]
            it["updated"] = time.time()
            if added and it.get("written"):
                it["stale"] = True  # new details: the sheet is written again at the next scan
            self.save(st)
            return True

    def _similar(self, title: str) -> str:
        """Same story given twice in one scan or across two scans: most title words in common."""
        words = set(re.findall(r"\w{3,}", title))
        if len(words) < 3:
            return ""
        with self.lock:
            items = self.load()["items"]
        for x in items:
            w = set(re.findall(r"\w{3,}", x["title"]))
            if w and len(words & w) >= 0.7 * min(len(words), len(w)):
                return x["id"]
        return ""

    def write(self, iid: str) -> dict:
        """The presenter's sheet, from the text of the articles (read from the sites, else the RSS excerpt)."""
        with self.lock:
            it = dict(self._get(self.load(), iid))
        texts, depth = [], 0
        srcs = sorted(it["sources"], key=lambda x: -x["when"])[:5]  # newest first: new details count
        with ThreadPoolExecutor(5) as ex:
            bodies = list(ex.map(_source_text, srcs))
        for s, body in zip(srcs, bodies):
            depth += len(body)
            if body or s["title"]:
                when = datetime.fromtimestamp(s["when"], MOROCCO).strftime("%Y-%m-%d %H:%M")
                texts.append(f"[{s['name']}، {when}] {s['title']}\n{body[:5000]}")
            if sum(len(t) for t in texts) > 15000:
                break
        if it.get("note"):
            texts.insert(0, it["note"][:8000])
            depth += len(it["note"])
        if not texts:
            raise RuntimeError("Ma l9itch nass dyal l khbar")
        out = gemini_json(self.key, self.models, WRITE.format(now=now_str()), [{"text": "\n\n---\n\n".join(texts)}],
                          WRITE_SCHEMA, temperature=0.3, timeout=150)
        with self.lock:
            st = self.load()
            cur = self._get(st, iid)
            for k in SHEET:
                cur[k] = _clean(out.get(k, ""), 3000 if k == "script" else 600, keep_lines=k == "script")
            cur["script"] = re.sub(r"\s*(المقطع\s*\d+\s*:)", r"\n\1", cur["script"]).strip()  # one part per line
            cur["facts"] = [f for f in (_clean(x, 300) for x in out.get("facts") or []) if f][:10]
            if cur["written"]:
                cur["refreshed"] = time.time()  # written again (new details or by hand)
            cur["written"] = True
            cur["stale"] = cur["edited"] = False
            cur["thin"] = depth < 500  # only titles: the presenter must read the article
            if cur["title_ar"]:
                cur["title"] = cur["title_ar"]
            self.save(st)
            return cur

    def add(self, link: str = "", text: str = "") -> dict:
        """A story added by hand: a link (the page is read) or a pasted text. The sheet is written at once."""
        link, text = link.strip(), text.strip()
        if link and not link.startswith(("https://", "http://")):
            raise ValueError("Lien ghalat")
        body = ""
        if link:
            try:
                body = page_text(link)
            except Exception as e:
                if not text:
                    raise RuntimeError(f"Ma qdertch n9ra l page ({e.__class__.__name__}). 7tt nass l khbar.")
        if not body and not text:
            raise RuntimeError("Ma l9itch nass f had l page. 7tt nass l khbar.")
        name = (urlparse(link).hostname or "").removeprefix("www.") if link else "✍"
        src = {"name": name, "title": "", "link": link, "when": time.time(), "text": body[:600]}
        it = self._new("…", [src], 0, "maroc", "autre", "hand")
        with self.lock:
            st = self.load()
            self._get(st, it["id"])["note"] = (text + "\n\n" + body).strip()[:12000]
            self.save(st)
        try:
            return self.write(it["id"])
        except Exception:
            self.delete(it["id"])
            raise

    def notify_story(self, it: dict, skip: str = "") -> int:
        if not self.notify:
            return 0
        n = len({s["name"] for s in it["sources"]})
        body = (it.get("hook") or it.get("context") or "")[:200] + (f" · {n} sources" if n > 1 else "")
        return self.notify("🎙 " + (it.get("title_ar") or it["title"]), body, skip=skip, url="/?tab=info")


def _source_text(s: dict) -> str:
    """Text of the article page, else the RSS excerpt. Google News links are not read."""
    body = s.get("text", "")
    if "news.google.com" not in s["link"]:
        try:
            body = page_text(s["link"]) or body
        except Exception:
            pass
    return body


def page_text(url: str) -> str:
    """Main text of a news page: the <p> paragraphs (enough for Moroccan news sites), else og:description."""
    r = net.get(url, timeout=20, follow_redirects=True, headers=UA)
    r.raise_for_status()
    doc = r.text
    doc = re.sub(r"(?is)<(script|style|noscript|header|footer|nav|aside|form)\b.*?</\1>", " ", doc)
    paras = []
    for p in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", doc):
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", p))).strip()
        if len(t) >= 40 and t not in paras:
            paras.append(t)
    text = "\n".join(paras)
    if len(text) < 200:
        m = re.search(r'(?is)<meta[^>]+(?:property|name)=["\'](?:og:description|description)["\'][^>]+content=["\']([^"\']+)', r.text)
        if m:
            text = (html.unescape(m.group(1)) + "\n" + text).strip()
    return text[:8000]


def _name(a: dict) -> str:
    """Outlet name; Google News sometimes gives the site address in place of the name."""
    n = a["source"].strip()
    if n.startswith(("http://", "https://")):
        n = (urlparse(n).hostname or n).removeprefix("www.")
    return n[:60]


def _clean(v, n: int, keep_lines: bool = False) -> str:
    s = str(v or "")
    if keep_lines:
        s = "\n".join(re.sub(r"[ \t]+", " ", x).strip() for x in s.splitlines())
        return re.sub(r"\n{3,}", "\n\n", s).strip()[:n]
    return re.sub(r"\s+", " ", s).strip()[:n]

