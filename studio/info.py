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

import html
import json
import re
import threading
import time
import traceback
import uuid
from datetime import datetime
from urllib.parse import quote_plus, urlparse

import httpx

from .article import gemini_json
from .events import MOROCCO, _feed

STATUSES = ("new", "pick", "done", "skip")
SCOPES = ("fes", "maroc", "monde")
CATS = ("politique", "societe", "faits", "economie", "sport", "monde", "autre")
KEEP_HOURS = 72       # stories older than this are removed (except those picked for the show)
NEWS_HOURS = 24       # articles older than this are not read
BATCH = 60            # articles per Gemini call
MIN_SCORE = 7         # under this, a story is not kept (6 for Fès-Meknès)
PUSH_SCORE = 8        # from this, the story goes to the phones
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
- score: من 1 إلى 10، قوة الخبر للبرنامج (10 = الكل سيتحدث عنه اليوم). احتفظ فقط بما يستحق 7 فما فوق (6 لأخبار جهة فاس مكناس)، إلا إذا كان match.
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

WRITE = """أنت تحضّر ورقة الخبر لمقدم برنامج أخبار بالدارجة المغربية على إنستغرام (جريدة "سايس بريس"، فاس).
تاريخ الآن: {now}. تصلك نصوص الخبر من مصدر أو أكثر. استعمل فقط ما في النصوص، بدون أي اختراع،
ولا تذكر أسماء المنابر داخل السكريبت. إذا اختلفت المصادر في رقم أو معلومة، اذكر ذلك في unclear.
تجاهل تعليقات القراء إن وجدت في النص.
إذا كان النص قليلا (عنوان فقط مثلا)، اكتب سكريبت قصيرا بما هو موجود فقط، واذكر في unclear أن التفاصيل ناقصة.
أعط:
- title_ar: عنوان الخبر بالعربية الفصحى، جملة واحدة واضحة فيها الأهم (من؟ ماذا؟ أين؟ رقم إن وجد).
- title_fr: نفس العنوان بالفرنسية.
- title_en: نفس العنوان بالإنجليزية.
- hook: الجملة الأولى التي يقولها المقدم بالدارجة لشد الانتباه (قصيرة، بدون كذب ولا تهويل).
- script: ما يقوله المقدم، 80 إلى 140 كلمة (30 إلى 50 ثانية)، بالدارجة المغربية الحقيقية المكتوبة بالحروف العربية،
  كما يتكلم شاب مغربي أمام الكاميرا: "وقعات"، "ماتو"، "كاين"، "دابا"، "بزاف"، "حيت"، "باش"، "اللي"، "ديال"، "غادي"، "ولكن".
  ممنوع نسخ جمل الفصحى من المقال ("شهد الإقليم"، "خلف الحادث"، "في حين"، "حيث"): أعد قولها بالدارجة.
  تبقى الأسماء الرسمية والأرقام كما هي. يبدأ بالـ hook، يحكي الخبر بالترتيب: شنو وقع، فين، إمتى، شكون، الأرقام،
  وعلاش مهم، ويختم بسؤال قصير للمتابعين.
  مثال على الأسلوب: "خبر خايب من سيدي إفني: حافلة ديال النقل العمومي تقلبات البارح فالعشية، وماتو فيها 9 ديال الناس
  وتجرحو كثر من 40. النيابة العامة حلات بحث باش تعرف شنو وقع بالضبط..." 
- facts: من 3 إلى 7 معلومات أساسية قصيرة بالعربية (شكون، شنو، فين، إمتى، الأرقام، المصدر الرسمي إن وجد).
- context: سطر أو سطران بالعربية: الخلفية ولماذا يهم الخبر المغاربة.
- unclear: ما ليس مؤكدا أو ما تختلف فيه المصادر أو ما ينقص، بالعربية، أو "".
- official: الجهة الرسمية التي أعلنت الخبر (وزارة، بلاغ، محكمة...) إن ذكرت، أو ""."""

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
        for name, url in SOURCES:
            try:
                arts += _feed(name, url)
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
            todo = [x for x in self.load()["items"] if not x["written"] and x["status"] != "skip"]
        ids = {x["id"] for x in new}
        todo.sort(key=lambda x: (x["id"] not in ids, -x["score"], -x["created"]))
        for it in todo[:WRITE_MAX]:
            try:
                self.write(it["id"])
            except Exception as e:
                print("info write:", e, flush=True)
        with self.lock:
            items = {x["id"]: x for x in self.load()["items"]}
        return {"new": [items[x["id"]] for x in new if x["id"] in items], "seen": len(fresh)}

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
            for s in srcs:
                if s["link"] not in links and len(it["sources"]) < 12:
                    it["sources"].append(s)
                    links.add(s["link"])
            it["updated"] = time.time()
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
        for s in it["sources"][:4]:
            body = s.get("text", "")
            if "news.google.com" not in s["link"]:
                try:
                    body = page_text(s["link"]) or body
                except Exception:
                    pass
            depth += len(body)
            if body or s["title"]:
                texts.append(f"[{s['name']}] {s['title']}\n{body[:5000]}")
            if sum(len(t) for t in texts) > 12000:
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
            cur["facts"] = [f for f in (_clean(x, 300) for x in out.get("facts") or []) if f][:10]
            cur["written"] = True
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


def page_text(url: str) -> str:
    """Main text of a news page: the <p> paragraphs (enough for Moroccan news sites), else og:description."""
    r = httpx.get(url, timeout=20, follow_redirects=True, headers=UA)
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

