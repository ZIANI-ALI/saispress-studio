"""Info: the news our presenter will tell on camera (a daily news show in Darija, like the big Moroccan news pages).

- Every 10 minutes Studio reads the RSS of Moroccan news sites, local papers included, and Google News (Morocco + one search per region).
- The strongest story counts, whatever the town, and one from Fès every day (user's rule, 25/12/2026): each story has its town.
- Gemini picks the stories that work for the show and gives points (picture, people, shock, share); the score out of 10 is
  the chance that the video goes far.
  The same story seen in another outlet adds a source to the story already kept, it does not make a new one.
- For each new story Studio reads the article pages and Gemini writes the presenter's sheet: titles in
  Arabic / French / English, 3 hooks (the best one opens the script), the Darija script, what the screen shows, the key facts, the context, what is not confirmed.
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
from .article import GeminiQuota, gemini_json, lite_first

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
BATCH = 30            # articles per Gemini call: with 60 it forgot about one story in four, local ones first (583 articles, 25/12/2026)
MIN_SCORE = 8         # under this, a story is not kept, whatever the town
FES_MIN = 7           # Fès-Meknès: one story a day is told and filmed there, so there must always be a few to choose from
PUSH_SCORE = 9        # from this, the story goes to the phones
WRITE_MAX = 12        # sheets written per scan (the rest wait for the next scan)
# Gemini is free up to about 560 calls a day for everything (voice articles, checks, Facebook texts too):
PICK_MIN = 30         # new articles are given to Gemini when there are this many...
PICK_WAIT = 20 * 60   # ...or when the last ones were given this long ago (seconds). «Qelleb daba» does not wait
WRITE_DAY = 250       # automatic sheets per day, strongest stories first; the others have a button in the page
REWRITE_SCORE = 9     # new details: the sheet is written again by itself only for the show («F l7al9a») or from this score
REWRITE_EVERY = 2 * 3600
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"}

_GN = "https://news.google.com/rss/search?q={q}+when:1d&hl={hl}&gl=MA&ceid=MA:{hl}"
# One search per region on what happens to people there: a strong story must be found in any town. Names that are also common words
# or towns of other countries are written with «ب» ("in") or left out, alone they bring foreign news («العيون», «القنيطرة», «سطات»).
_EVENTS = "(حادث OR حريق OR انهيار OR وفاة OR مصرع OR تسمم OR فاسدة OR اختناق OR غاز OR اعتداء OR توقيف OR سرقة OR اختفاء OR تلاميذ OR مستشفى)"
REGIONS = (
    "فاس OR مكناس OR تازة OR تاونات OR صفرو OR إفران OR الحاجب OR بولمان",
    '"الدار البيضاء" OR "بالبيضاء" OR "بالمحمدية" OR "ببرشيد" OR "بسطات" OR "بالجديدة" OR "سيدي بنور" OR بنسليمان',
    'الرباط OR سلا OR تمارة OR الخميسات OR "بالقنيطرة" OR "سيدي قاسم" OR "سيدي سليمان"',
    "طنجة OR تطوان OR الحسيمة OR العرائش OR شفشاون OR وزان OR الفنيدق",
    'مراكش OR آسفي OR الصويرة OR شيشاوة OR الحوز OR "قلعة السراغنة"',
    'أكادير OR تارودانت OR تيزنيت OR كلميم OR ورزازات OR زاكورة OR "سيدي إفني" OR طانطان OR "بالعيون"',
    "وجدة OR الناظور OR الدريوش OR جرادة OR تاوريرت OR جرسيف",
    '"بني ملال" OR خريبكة OR خنيفرة OR أزيلال OR "الفقيه بن صالح" OR ميدلت OR الراشيدية',
)
SOURCES = [  # (name, url): checked from the PC on 2026-12-06, the local papers on 2026-12-25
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
    # Local papers and those that carry local stories. Their pages can be read; a Google News link gives the headline only.
    ("Sefrou Press", "https://sefroupress.com/feed"),                   # Fès-Meknès
    ("Al3omk", "https://al3omk.com/feed"),
    ("Attasiaa", "https://www.attasiaa.com/feed"),
    ("Rue20", "https://rue20.com/feed"),
    ("Le Site Info", "https://ar.lesiteinfo.com/feed"),
    ("Al Aoual", "https://alaoual.com/feed"),
    ("Al Jarida 24", "https://aljarida24.ma/feed"),
    ("Kech24", "https://kech24.com/feed"),                              # Marrakech
    ("Press Tetouan", "https://presstetouan.com/feed"),                 # Tetouan, Tanger
    ("Larache News", "https://larachenews.com/feed"),                   # Larache
    ("NadorCity", "https://www.nadorcity.com/xml/syndication.rss"),     # Nador, Oriental
    ("Zaio City", "https://zaiocity.net/feed"),                         # Nador, Oriental
    ("Agadir24", "https://agadir24.info/feed"),                         # Agadir, south
    ("Sabah Agadir", "https://sabahagadir.ma/feed"),                    # Agadir, south
    ("Milafat Tadla", "https://milafattadla24.com/feed"),               # Beni Mellal
    ("Atlas Scoop", "https://www.atlasscoop.com/feed"),                 # Azilal
    ("Google News", "https://news.google.com/rss?hl=ar&gl=MA&ceid=MA:ar"),
    ("Google News", "https://news.google.com/rss?hl=fr&gl=MA&ceid=MA:fr"),
    ("Google News", _GN.format(q=quote_plus("(فاس OR مكناس OR إفران OR صفرو OR تازة OR تاونات OR الحاجب)"), hl="ar")),
    ("Google News", _GN.format(q=quote_plus("المغرب (عاجل OR الحكومة OR البرلمان OR الأمن OR المنتخب OR أسعار)"), hl="ar")),
    *[("Google News", _GN.format(q=quote_plus(f"({r}) {_EVENTS}"), hl="ar")) for r in REGIONS],
]
SOURCE_NAMES = sorted({n for n, _ in SOURCES})

# The score = the chance that the VIDEO goes far, not the importance of the story. Weights from 600 reels of the account
# (4 Oct - 22 Dec 2026; hit = 3 times the median of its month, 20% of all reels): crime and police 33%, a striking real
# picture 27%, politics 11%, football 10%, prices and money 9%; a number in the title did not help (15% against 21%).
# Then checked on 230 reels of 8 other pages, 150 strong and 80 weak (23/12/2026, Marketing/Base-videos): daily life, money and
# safety are 41% of the strong and 19% of the weak; culture, history and foreign news 14% and 33%; a dry opening 4 of 69 and 11 of 39.
# "open" = how the video can begin. A story with no strong opening is not kept. No controversy opening (user's rule, 23/12/2026).
OPENS = ("khatar", "waqe3", "tahdir", "naf3", "tswira", "tanaqod", "walou")
OPEN_MAX = 6  # no strong opening
USEFUL = ("naf3", "tahdir")  # money or a warning that concerns everybody: not shocking, but it goes far too, so shock is counted full
POINTS = {"image": 3, "people": 3, "shock": 2, "share": 1, "fresh": 1}  # fresh is counted here, from the date
DRY_MAX = 5
OLD_MAX = 3  # the story must be new (user's rule, 23/12/2026): what is told happened today or yesterday, else it is not kept
VIRAL = """viral: فرصة أن ينتشر الفيديو على إنستغرام (وليس أهمية الخبر). كن صارما: أغلب الأخبار لا تنتشر.
  - image من 0 إلى 3: الصورة. 3 = يوجد فيديو أو صورة حقيقية قوية للحدث نفسه؛ 2 = مكان أو شيء معروف يسهل تصويره؛ 1 = صورة عامة فقط؛ 0 = لا شيء يُرى.
  - people من 0 إلى 3: يمس الناس. 3 = خطر يمكن أن يقع لأي شخص أو لأولاده (الأكل، المدرسة، الطريق، البيت)، ولو وقع في قرية صغيرة؛ 2 = يغير الحياة اليومية لكثيرين؛
    1 = يهم فئة صغيرة، أو خبر من الخارج لا يغير شيئا عند المغاربة؛ 0 = يهم المسؤولين فقط، أو ثقافة وتاريخ بلا أثر على حياة الناس.
    اسأل: هل يمس جيب المتفرج أو بيته أو سلامته أو أولاده؟ إذا كان الجواب لا، فلا تعط أكثر من 1.
  - shock من 0 إلى 2: 2 = جريمة أو حادث أو أمر لا يتوقعه أحد؛ 1 = مفاجأة متوسطة؛ 0 = خبر متوقع.
  - share 0 أو 1: 1 = سيرسله الشخص لعائلته أو أصدقائه، أو سيسأل "أين؟ من؟".
  - dry: true إذا كان الخبر مجرد إجراء أو نشاط رسمي (تأجيل، تعيين، إعفاء، بلاغ، استقبال، تصريح) أو مباراة عادية أو أرقام اقتصادية عامة،
    بلا ضحايا ولا ضرر مباشر للناس.
  - open: بماذا يمكن أن تبدأ الجملة الأولى في الفيديو، بما هو مكتوب فقط: khatar = خطر أو ضرر وقع للناس؛ waqe3 = حدث ملموس يصلح بعد "شنو واقع؟"؛
    tahdir = شيء قادم يجب أن يحتاط منه الناس؛ naf3 = شيء محدد يتغير في مال الناس أو يومهم؛ tswira = فيديو أو صورة حقيقية قوية للحدث؛
    tanaqod = حقيقتان لا تجتمعان عادة؛ walou = لا شيء من هذا (إجراء، تصريح، رد على تصريح، جدل وضجة بلا حدث).
  - day: تاريخ آخر شيء وقع فعلا في هذه القصة (YYYY-MM-DD): يوم الحادث، يوم الحكم، يوم الإعلان. ليس تاريخ نشر المقال، ولا موعدا قادما.
    مقال جديد عن حدث قديم = التاريخ القديم. إذا كان النص يقول "اليوم" أو "أمس" فاحسبه من تاريخ المقال. إذا لم يظهر أي تاريخ: "".
  - why: جملة واحدة بالدارجة المغربية بالحروف العربية: ما الذي يرفع الفرصة وما الذي ينقصها."""
_V = {"type": "OBJECT", "properties": {**{k: {"type": "INTEGER"} for k in ("image", "people", "shock", "share")},
                                       "dry": {"type": "BOOLEAN"},
                                       "open": {"type": "STRING", "enum": list(OPENS)}, "day": {"type": "STRING"}, "why": {"type": "STRING"}},
      "required": ["image", "people", "shock", "share", "dry", "open", "day", "why"],
      "propertyOrdering": ["image", "people", "shock", "share", "dry", "open", "day", "why"]}

PICK = """أنت رئيس تحرير برنامج أخبار يومي على إنستغرام لجريدة "سايس بريس" (فاس، المغرب).
مقدم البرنامج يحكي الأخبار بالدارجة أمام الكاميرا في فيديو قصير (35 إلى 40 ثانية)، بأسلوب الصفحات المغربية الكبيرة:
خبر قوي، واضح، يهم المغاربة ويتحدثون عنه، مع المصادر.
البرنامج لكل المغرب: نريد أقوى خبر أينما وقع، في مدينة كبيرة أو في قرية بعيدة. اسم المدينة لا يزيد في النقط ولا ينقص منها، وفاس مثل غيرها:
احكم فقط على ما وقع للناس.
تاريخ ومكان الآن: {now} (توقيت المغرب).
تصلك قائمة أخبار مرقمة (المصدر، ساعة النشر، العنوان، مقتطف)، ثم قائمة القصص التي احتفظنا بها من قبل (id: العنوان).
اجمع الأخبار التي تحكي نفس القصة، واختر القصص الصالحة للبرنامج. الأولوية لما يمس حياة الناس وجيبهم وسلامتهم:
- قرارات الحكومة والبرلمان والقوانين التي تمس حياة الناس، الأسعار والضرائب والأجور، التعليم والصحة والنقل.
- ما وقع للناس في أي مدينة أو قرية: تسمم، أكل فاسد، حريق، اختناق بالغاز، انهيار، حادث خطير، اعتداء، طفل أو تلميذ في خطر، ضرر في مستشفى أو مدرسة.
- قضايا الأمن والجرائم الكبيرة والمحاكمات التي يتابعها الرأي العام.
- علاقات المغرب الخارجية والصحراء والجزائر، المنتخب والكرة حين يكون الخبر كبيرا، المغاربة في الخارج.
- الأرقام المفاجئة.
- جهة فاس مكناس: البرنامج يحكي خبرا منها كل يوم، فاذكر أخبارها المتوسطة أيضا، لكن بنفس النقط الصارمة.
- الأخبار الدولية فقط إذا كانت كبيرة جدا أو تمس المغرب.
لا تختر أبدا خبرا قديما: يجب أن يكون الحدث نفسه (أو تطور جديد فيه) وقع اليوم أو أمس، ولو كان المقال جديدا.
لا تختر: البلاغات الروتينية، الأنشطة البروتوكولية، المقالات التحليلية والآراء، الجدل والضجة على مواقع التواصل والردود بين السياسيين أو المشاهير
(إلا إذا وقع حدث فعلي: قرار، توقيف، ضرر؛ حينها احكم على الحدث وحده)، الإعلانات، أخبار المشاهير التافهة، النتائج الرياضية العادية، الطقس العادي.
لكل قصة:
- items: أرقام الأخبار التي تحكيها (رقم واحد أو أكثر).
- match: id القصة القديمة إذا كانت نفس القصة (نفس الحدث بالضبط)، وإلا "".
- {viral}
- city: أين وقع الخبر، بالاسم وحده: المدينة أو الإقليم في المغرب (طنجة، الدار البيضاء، الدريوش)، أو البلد إذا وقع في الخارج (إيطاليا).
  إذا كان الخبر يهم المغرب كله وليس مكانا واحدا: "".
- scope: fes (جهة فاس مكناس: فاس، مكناس، تازة، تاونات، صفرو، إفران، الحاجب، بولمان)، maroc (أي مكان آخر في المغرب، أو المغرب كله)، monde.
- cat: politique، societe، faits (أمن وجرائم وحوادث)، economie، sport، monde، autre.
- title: عنوان قصير بالعربية، فيه اسم المدينة إذا كانت.
إذا لم يكن أي خبر صالح: stories = []."""

_ST = {"type": "OBJECT",
       "properties": {"items": {"type": "ARRAY", "items": {"type": "INTEGER"}}, "match": {"type": "STRING"},
                      "viral": _V, "city": {"type": "STRING"}, "scope": {"type": "STRING", "enum": list(SCOPES)},
                      "cat": {"type": "STRING", "enum": list(CATS)}, "title": {"type": "STRING"}},
       # all required: with fewer, Gemini leaves the rest out
       "required": ["items", "match", "viral", "city", "scope", "cat", "title"],
       "propertyOrdering": ["items", "match", "viral", "city", "scope", "cat", "title"]}
PICK_SCHEMA = {"type": "OBJECT", "properties": {"stories": {"type": "ARRAY", "items": _ST}}, "required": ["stories"]}

WRITE = """نتا كاتب سكربتات إخبارية محترف لفيديوهات قصيرة (Reels / TikTok) لجريدة "سايس بريس" (فاس).
الفيديو: المقدم كيهضر قدام الكاميرا فالجهة الفوقانية ديال الشاشة، وصورة ديال الخبر لتحت من أول ثانية، وعنوان كبير الفوق.
تاريخ الآن: {now}. كتوصلك نصوص الخبر من مصدر ولا كثر (كل نص قدامو [اسم المنبر، التاريخ]).
اللي تعلمنا من 600 فيديو ديالنا ومن 230 فيديو ديال 8 صفحات كبار (150 ناجح و80 طايح): اللي كيخرج كيخرج فأول 3 ثواني.
اللي نجح بدا بالخطر اللي يقدر يوقع لأي واحد ("تسمم 12 زبون") ولا بـ "شنو واقع" ومعاها الحدث.
واللي طاح بدا بالإجراء ("تأجيل محاكمة..."، "عزل قائد...") ولا بوجه المقدم بوحدو بلا صورة ديال الخبر.
واللي بقاو الناس كيتفرجو فيه عطا جوج معلومات ولا كثر فأول 6 ثواني، والثانية كتكبر الأولى. اللي عطا معلومة وحدة ومن بعدها "شنو واقع؟"
ولا المحكمة ولا المصدر، الناس خرجو منو فالثانية 10.

1. التدقيق (إجباري):
- خدم غير بالمعلومات اللي فالنصوص، وما تخترع حتى تفصيل من راسك. قارن بين المصادر: الأرقام، التواريخ، المدن،
  الصفات القانونية، وشنو اللي جديد مقارنة بالقديم. إيلا تختالفو فشي رقم ولا معلومة، قولها فـ unclear.
- القاعدة الأساس فكل خبر على جريمة ولا شبهة: كل متهم بريء حتى تثبت إدانته. طبقها فكل بلاصة (title_ar، title_fr، title_en، facts، angle، hooks، script، scenes، context):
  * قبل الحكم: "مشتبه فيه" ولا "متهم" فكل جملة كتنسب ليه الفعل، ماشي غير فالأولى. ممنوع "فلان قتل / سرق / نصب" بوحدها، وممنوع نهائيا
    "القاتل"، "المجرم"، "الجاني"، "الشفار"، "النصاب"، "السفاح"، "تورط"، "فضيحة". "حسب بعض المصادر" بوحدها ما كتكفيش: كلمة "متهم" ولا "مشتبه فيه" خاصها تبقى.
  * التوقيف، الحراسة نظرية، المتابعة، والاعتراف ماشي إدانة. الاعتراف كيتقال غير هكا: "حسب البحث، اعترف".
  * حكم ابتدائي ماشي نهائي: قول "المحكمة حكمات عليه ابتدائيا"، وقول بلي الحكم قابل للاستئناف. غير الحكم النهائي كيسمح بـ "مدان".
  * سمية المتهم ولا التصويرة ديالو ولا العنوان ديالو: ممنوعين إيلا كان مواطن عادي.
  * المقطع 1 براسو كيقول "مشتبه فيه": "بوليس مراكش وقف مشتبه فيه بصناعة الصواعق" ماشي "وقف شخص كيصاوب الصواعق".
  * السؤال الأخير عمرو ما يطلب من الناس يسميو ولا يعرفو المتهم ("شكون مول القهوة؟"، "شكون اللي دارها؟"): سولهم على حياتهم ("واش كاين الأمن فحومتك؟").
  * إيلا المتهم ولا المحامي ديالو نكر ولا جاوب فالنصوص، قولها فالسكربت.
- إيلا كانت شي معلومة ناقصة ولا ما مأكداش، قولها بصراحة فـ unclear. تجاهل تعليقات القراء إيلا كانو فالنص.
- إيلا كان النص قليل (عنوان بوحدو مثلا)، كتب سكربت قصير غير باللي كاين، وقول فـ unclear بلي التفاصيل ناقصة.

2. الزاوية (angle): قبل ما تكتب، قلب فالنصوص على أقوى حاجة إنسانية: شكون تضرر، شحال، فين، وشنو يقدر يوقع لأي واحد فينا.
بزاف ديال المرات كتكون مدفونة فآخر المقال. كتبها فجملة وحدة. هي اللي كتبدا، ماشي المحكمة ولا الوزارة ولا التاريخ.
مثال للفكرة فقط: الخبر "تأجيل محاكمة فملف انهيار عمارة" كيبدا بشحال ديال الناس ماتو، ومن بعد التأجيل.

3. الـ Hooks (hooks): أهم حاجة فالفيديو. الهدف: قل من 35% ديال الناس يخرجو فأول 3 ثواني.
كتب 3 hooks مختلفين بصح (ماشي نفس الجملة معاودة)، بهاد الترتيب:
- الأول: type = waqe3 (شنو واقع؟): كيبدا بـ "شنو واقع" ومعاها البلاصة ولا الناس، ومن بعدها مباشرة الحدث براسو فنفس الجملة.
  ممنوع "شنو واقع؟" بوحدها بلا حدث، وممنوع يكون الحدث إجراء ("تأجلات"، "تعين").
- الثاني: type = khatar (خطر / شنو وقع للناس): بدا بالضرر ولا بالخطر اللي يقدر يوقع لأي واحد: شحال تضرر، فين، بآش.
  إيلا ما كاين فالنصوص حتى خطر ولا ضرر حقيقي، ما تخترعوش: كتب بلاصتو نوع آخر من اللائحة اللي لتحت.
- الثالث: اختار النوع اللي كيليق بالخبر بصح. إيلا ما كيليق حتى واحد، كتب غير جوج hooks:
  - type = tahdir (تحذير): حاجة جاية ولا واقعة دابا وخاص الناس يعرفوها باش يحميو راسهم ولا فلوسهم، مع الوقت ولا البلاصة.
    بدا بالحاجة براسها ("هاد النوع ديال التمر فيه مادة سامة")، ماشي بـ "ردوا بالكم" ولا "رد البال".
  - type = naf3 (كيمس الجيب ولا النهار): شنو غادي يتبدل للمتفرج: الثمن، الوقت، الورقة، الخدمة. قول الحاجة بالضبط، ماشي "قرار جديد مهم".
  - type = tswira (شوف هاد التصويرة): "هاد الفيديو اللي كتشوفو..." غير إيلا كان مكتوب فالنصوص بلي كاين فيديو ولا تصويرة ديال الحدث براسو.
  - type = tanaqod (جوج حوايج ما كيتجمعوش): جوج حقائق من النصوص، وحدة عكس اللي كيتسنى المتفرج.
لكل hook:
- say (الكلام): دارجة بالحروف العربية، ماشي فصحى، من 5 حتى 9 كلمات، كيتقال ف3 ثواني. مباشر: شكون + شنو دار ولا شنو وقع ليه + فين. الفعل قريب من البداية.
  فين: سمية المدينة. إيلا وقع الخبر فجماعة ولا دوار ما معروفش، قول الإقليم ولا المدينة القريبة إيلا كانت مكتوبة فالنصوص.
  السن، التواريخ، والأوصاف ("فجريمة أسرية"، "فحادث مأساوي") ما كيدخلوش هنا: بلاصتهم فالمقطع 2.
  مباشر: "مغربي مشتبه فيه بقتل مراتو وبنتو فإيطاليا." ماشي مباشر: "أم وبنتها البالغة من العمر 22 سنة تقتلو فجريمة أسرية بإيطاليا."
- screen (الكتابة فالشاشة): من 2 حتى 5 كلمات، كتفهم الخبر بلا صوت. فالنوع waqe3 تقدر تكون "شنو واقع: " ومعاها الحدث. ممنوع عنوان رسمي ديال جريدة.
- shot (الصورة لتحت من أول ثانية): البلاصة من برا، الشارع، السلعة، الوثيقة، خريطة. حاجة نقدرو نصوروها ولا نلقاوها، وما فيهاش المقدم
  ولا وجه ديال ضحية ولا ديال طفل. ما توصفش مشهد كأنه وقع إيلا ما كانش فالنصوص.
- next (الجملة 2): المعلومة الثانية: جديدة، وكتكبر الأولى. شكون تضرر ولا شكون كان فيها، شحال، شنو الخطر اللي زاد، ولا شنو وقع من بعد.
  من 4 حتى 8 كلمات، باش say و next بجوج يتقالو ف6 ثواني. خاصها تكون مكتوبة فالنصوص، ومختلفة فكل hook إيلا كانت كاينة.
  ممنوع فيها: السؤال ("شنو واقع؟"، "شنو القصة؟")، المصدر، المحكمة، التاريخ، ومعاودة say بكلمات خرين ("تحكم عليه بالحبس" ومن بعدها "تسلطات عليه العقوبة").
  إيلا ما كاينة فالنصوص حتى معلومة ثانية بصح: "".
أمثلة للشكل فقط (خبر آخر، ما تاخدش منو معلومات):
waqe3: say "شنو واقع فحمامات طنجة؟ حمام تسد والزبناء وسطو." screen "شنو واقع: حمام تسد"
khatar: say "عشرة ديال الناس تخنقو فحمام فطنجة." screen "10 تخنقو فحمام"
shot "باب الحمام مسدود وعليه ورقة الإغلاق" next "وبيناتهم عروسة كانت كتوجد للعرس ديالها."
الرقم ماشي نوع بوحدو: إيلا كاين رقم قوي فالنصوص، دخلو فـ waqe3 ولا khatar، رقم واحد بوحدو ومعاه الناس ولا الضرر.
ممنوع فـ say و screen و next:
- الجدل: "جدل"، "ضجة"، "انقسام"، "الناس مقسومين"، "شعلات مواقع التواصل"، "فلان كيرد على فلان". هاد البداية ممنوعة تماما: قول شنو وقع بصح.
- البداية بسؤال "واش...؟": السؤال الوحيد المسموح فالبداية هو "شنو واقع". أسئلة المتفرج بلاصتها فآخر السكربت.
- "سلام"، "مرحبا بيكم"، "فهاد الفيديو"، "خبر جديد"، "ردوا بالكم"، وأي تقديم للمقدم ولا لسايس بريس.
- البداية بتاريخ، ولا بسمية مؤسسة ولا محكمة، ولا بـ "أفادت مصادر" ولا "حسب"، ولا بإجراء ("تأجيل"، "عزل"، "إدانة"، "قضت").
- الكذب باش تجبد الناس: كل كلمة وكل رقم خاصهم يكونو فالنصوص. إيلا كانت غير شبهة، قول "شبهة".
- اتهام شي واحد بلا حكم: إيلا القضية مازال، قول "مشتبه فيه" ولا "متهم". ممنوع "تورط"، "فضيحة"، "مشبوهة"
  على شي واحد ولا شركة مازال غير خاضعين للبحث، حتى فـ screen و shot و scenes.
- فالجرائم اللي مازال ما تحكمش فيها: بقا مباشر وبدا بالشخص، غير زيد "مشتبه فيه" ("مغربي مشتبه فيه بقتل...")، ولا قول الحاجة المؤكدة اللي دار
  ("مغربي سلّم راسو للبوليس، ومراتو وبنتو مقتولين"). ممنوع "فلان قتل" بوحدها. إيلا كاين حكم نهائي، قولها مباشرة. إيلا كان ابتدائي، قول "ابتدائيا".
- الجمل الخاوية اللي غير كتوعد: "التفاصيل كتصدم"، "هزات المدينة"، "الناس مصدومين"، "ظروف غامضة". كل جملة فيها معلومة من النصوص.
- وصف ما كاينش فالنصوص ("كبير"، "مشهور"، "خطير").
- رقم تبدل ليه المعنى: "طفل فالرابعة من عمرو" ماشي "أربع سنين ديال الانتظار". كل رقم كيبقى مع الحاجة ديالو.
- كلام ديال مواطن واحد ولا شكاية على أنه حقيقة: قول "حسب الرواية ديالو" (وسط الجملة)، وكتبها فـ unclear.
best: رقم الترتيب ديال أحسن hook (1، 2 ولا 3). إيلا كان ضرر ولا خطر حقيقي على الناس: khatar. إيلا لا: اللي كيفهمو واحد ما سمعش بالخبر من قبل
من أول جملة.
best_why: علاش، فجملة وحدة بالدارجة، بلا ما تذكر سميات الحقول (say، next...).
weak: إيلا الخبر ضعيف وما فيه حتى hook حقيقي (إجراء بلا أثر على الناس، ولا غير جدل وتصريحات)، قول علاش فجملة وحدة وخلي hooks = [] و best = 0.
ما تخترعش. وإلا "".

4. شكل السكربت (script):
- دارجة مغربية نقية ومهنية مكتوبة بالحروف العربية (بلا لاتينية إلا فسميات خاصة ضرورية)، بحال إيلا كتعاود لصاحبك فالقهوة.
  ممنوع نسخ جمل الفصحى من المقال ("شهد الإقليم"، "خلف الحادث"، "في حين"، "حيث"، "إثر"، "أسفر"): عاود قولها بالدارجة.
  الأسماء الرسمية كيبقاو كيف ما هوما.
- الأرقام: كتبهم ديما بالأرقام، ماشي بالحروف: "500 درهم" ماشي "خمسمائة درهم"، "49,5" ماشي "تسعة وأربعين"، "2027"، "87%". نقل كل رقم كيف ما هو
  فالنص بالضبط، مع الوحدة ديالو (درهم، سنتيم، فالمية، لكل 100 ألف). ممنوع تحسب، تجمع، تحول الدرهم للسنتيم، ولا تقرب. قبل ما تسالي، راجع كل رقم
  فالسكربت و hooks و scenes مع النص. جوج وواحد عادي بالحروف.
- المدة: بين 35 و40 ثانية فالقراءة: السكربت كامل بين 90 و105 كلمة، وما يفوتش 110. إيلا كانت المعلومات قليلة، قصر وما تعمرش.
- جمل قصار: فكرة وحدة فكل جملة، 12 كلمة على الأكثر.
- 5 مقاطع، كل مقطع فسطر بوحدو كيبدا بـ "المقطع 1:"، "المقطع 2:"...
  المقطع 1 (0-7 ث) = say ديال أحسن hook ومن بعدها next ديالو، بنفس الكلمات بالضبط وبلا زيادة. إيلا كان weak: بدا مباشرة بأهم معلومة.
  المقطع 2 (7-14 ث) = حاجة جديدة على الحدث، بلا ما يعاود المقطع 1. كيبدا بالبلاصة، ولا بالوقت، ولا بكيفاش وقع. المصدر كيتقال غير هكا:
  "حسب بعض المصادر"، مرة وحدة فالسكربت كامل، فآخر الجملة. ممنوع يبدا بـ "حسب" ولا "وفق" ولا بالمحكمة ولا بالوزارة ولا بالنقابة ولا بالجمعية.
  مثال للشكل فقط: "الدخان دخل للحمام على الستة ديال العشية، والباب كان مسدود، حسب بعض المصادر."
  المقطع 3 والمقطع 4 (14-30 ث) = الحقائق، من الصغيرة للكبيرة. كل جملة فيها معلومة جديدة. ما تعاودش نفس المعلومة بكلمات خرين.
  المقطع 5 (30-40 ث) = شنو جاي من بعد ولا شنو مازال ما تعرفش (إيلا كان فالخبر شخص متهم ولا مشتبه فيه بلا حكم نهائي، زيد هنا هاد الجملة
  بالضبط: "وكل متهم بريء حتى تثبت إدانتو.")، ثم سؤال واحد ساهل يجاوب عليه أي واحد من حياتو، و"تهلاو!".
- ممنوع تذكر سمية المنبر اللي جا منو الخبر (جريدة، موقع، قناة، وكالة أنباء) فالسكربت ولا فـ hooks ولا فـ scenes، وممنوع "حسب النقابة" ولا "حسب الوزارة"
  ولا أي "حسب" بسمية: قول "حسب بعض المصادر". مؤسسة تقدر تبان غير إيلا كانت هي اللي دارت شي حاجة فالخبر ("النقابة كتطالب بتحقيق").
  إيلا كاين غير اتهام ولا رقم كتقولو جهة وحدة، كتب فـ unclear شكون قالو.
- ما تعمرش السكربت بتفاصيل من راسك (سبيطار، حراسة نظرية، نيابة عامة، ردود فعل الناس، نصائح...) إيلا ما كانوش مكتوبين فالنصوص.
- ممنوع تماما: "والنتيجة؟"، "والحكم؟"، "ردوا بالكم"، "الجواب هو"، "ونتوما شنو رأيكم فهاد الموضوع".

5. الصور (scenes): من المقطع 2 حتى لآخر مقطع، سطر واحد لكل مقطع (الصورة ديال المقطع 1 هي shot):
- part: رقم المقطع. show: شنو يبان فالشاشة: جوج لقطات مختلفين على الأقل، ساهلين يتصورو ولا يتلقاو (بلاصة، خريطة، وثيقة، حاجة، رقم كبير).
  ممنوع تصاور عامة بحال المطرقة ديال القاضي ولا المينوط، وممنوع وجه ديال ضحية ولا طفل. المقطع الأخير: المقدم وجهو قريب.
- text: الكتابة الكبيرة ديال هاد المقطع: رقم ولا من 1 حتى 4 كلمات، من السكربت.

عطيني:
- title_ar: عنوان الخبر بالعربية الفصحى، جملة وحدة واضحة فيها الأهم (شكون؟ شنو؟ فين؟ رقم إيلا كان).
- title_fr: نفس العنوان بالفرنسية.
- title_en: نفس العنوان بالإنجليزية.
- city: فين وقع الخبر، السمية بوحدها: المدينة ولا الإقليم فالمغرب (طنجة، الدار البيضاء، الدريوش)، ولا البلاد إيلا وقع برا المغرب (إيطاليا).
  إيلا كان الخبر كيهم المغرب كامل: "".
- scope: fes (جهة فاس مكناس)، maroc (أي بلاصة خرى فالمغرب، ولا المغرب كامل)، monde.
- facts: خلاصة قصيرة للمعطيات المؤكدة، من 3 حتى 7 نقط قصيرة.
- angle: كيف ما فالنقطة 2.
- hooks، best، best_why، weak: كيف ما فالنقطة 3.
- script: السكربت النهائي كامل، مقسم وجاهز للتصوير.
- scenes: كيف ما فالنقطة 5.
- {viral}
- context: سطر ولا جوج: الخلفية وعلاش الخبر كيهم المغاربة.
- unclear: النقط اللي خاصها تحقق قبل التصوير (اللي ما مأكداش، اللي كتختالف فيه المصادر، اللي ناقص)، ولا "".
- official: الجهة الرسمية اللي علنات الخبر (وزارة، بلاغ، محكمة...) إيلا تذكرات، ولا ""."""

HOOK_TYPES = ("waqe3", "khatar", "tahdir", "naf3", "tswira", "tanaqod")  # sheets from before 23/12/2026: natija, ra9m, so2al
HOOK_KEYS = ("type", "say", "screen", "shot", "next")
COLD = re.compile(r"(حسب|وفق|أفاد|كشف|أعلن|علن|البارح|اليوم|أمس|تأجيل|تأجل|عزل|إعفاء|إدانة|قضت|أصدرت|المحكمة|محكمة|القضاء|وزارة|الوزارة|النيابة|بلاغ|سلام|السلام|مرحبا|خبر جديد|واش\b|رد\w*\s+(?:ال)?بال)")
# Empty sentences that only promise ("the details will shock you"): taken out of the second sentence of the hook.
FILLER = re.compile(r"(?:ال)?تفاصيل|هز\w*\s+(?:المدينة|الرأي|المغرب)|صدم\w*\s+(?:الجميع|كاع|الناس)|مصدوم|ظروف غامضة|عاصفة")
# The second sentence must be a second fact. Measured on 24/12/2026: our two reels that went far gave 2 and 4 facts in the first 6 seconds
# (people stayed 19 and 21 s); five others gave one, then a question or the source (9 to 12 s). A question or the source is taken out.
NOFACT = re.compile(r"[؟?]|\A\W*و?(?:حسب|وفق|شنو\s+(?:واقع|وقع|القصة|القضية|الحكاية))\b")
# The source is never named in what the presenter says (user's rule, 25/12/2026): "according to <paper, site, union, ministry>" becomes
# "according to some sources", once. The page still shows the real sources. "According to his account / the data" is kept.
SOME = "حسب بعض المصادر"
OUTLET = (r"هسبريس|هيبريس|هيبابريس|هيب\s*بريس|هبة\s*بريس|مدار\s*(?:21|واحد\s+وعشرين)|برلمان(?:\.?كوم)?|كيفاش|فبراير|الصباح|لكم|فاس\s*نيوز|لاماب|كِ?شـ?\s*24|أكادير\s*24|ناظور\s*سيتي|بريس\s*تطوان|ملفات\s*تادلة|زنقة\s*20|زايو\s*سيتي|العرائش\s*نيوز|صباح\s*أكادير|أطلس\s*سكوب|صفرو\s*بريس|الجريدة\s*24|"
          r"العمق(?:\s+المغربي)?|بلبريس|اليوم\s*24|الأخبار|المساء|لو360|Le\s?360|Hespress\w*|MAP|Madar\s?21|Barlamane|Hibapress|Kifache|Febrayer|"
          r"Assabah|Lakome\d?|FesNews|Medias24|Kech\s?24|Agadir\s?24|Nador\s?City|Al3omk|Attasiaa|Rue\s?20|Le\s?Site\s?Info")
NAMED = re.compile(r"(?:\bو)?\b(?:ب?حسب|وفقا?)\s+(?:ل|ما\s+\w+\s+)?(?=[^،,.؛:؟?!\n]*?(?:\b(?:ال|لل|ل)?(?:جريدة|صحيفة|موقع|منصة|قناة|وكالة|مجلة|بلاغ|بيان|"
                   r"نقابة|وزارة|وزير|جمعية|محكمة|نيابة|ولاية|مرصد|هيئة|مديرية|مصدر|مصادر)\b|" + OUTLET + r"))(?!بعض\s+المصادر)"
                   r"(?:[^\s،,.؛:؟?!]+(?:\s+|(?=[،,.؛:؟?!\n]|\Z))){1,8}?(?=[،,.؛:؟?!\n]|\Z)")
# Somebody is said to have done it while no court has decided: the page asks to say "suspect".
ACCUSE = re.compile(r"(?<!جريمة )(?<!محاولة )(?<!ملف )(?<!تهمة )\bو?(?:قتل|دبح|ذبح|سرق|غتصب|اغتصب|نصب|ختلس|اختلس|عتدى|اعتدى|هرس|طعن|حرق)(?:ات|ها|هم|اتو|اتها|اتهم)?\b")
SUSPECT = re.compile(r"مشتبه|يشتبه|متهم|شبهة|اتهام|تهمة|بتهم")  # "according to" is not enough (user's rule, 25/12/2026: everybody is innocent until proven guilty)
GUILTY = re.compile(r"\b[وفبل]{0,2}(?:ال|لل)(?:قاتل|مجرم|مجرمين|جاني|جناة|شفار|شفارة|سفاح|نصاب|نصابة|مغتصب|معتدي)\b|\b[وف]?(?:تورط\w*|متورط\w*|فضيحة)\b")
FIRST = re.compile(r"ابتدائي|استئناف|طعن بالنقض|قابل للطعن")  # a judgement that is not the last one
ARREST = re.compile(r"\b[وف]?(?:ك[يت])?(?:وقف\w*|أوقف\w*|توقف\w*|توقيف|إيقاف|شدو\w*|شدات|اعتقل\w*|اعتقال)\b")
PERSON = re.compile(r"بوليس|الأمن\b|الدرك|شرطة|شخص|أشخاص|شاب|شبان|راجل|رجل|مرا\b|امرأة|سيدة|مغربي|مفتش|برلماني|رئيس|مسير|عصابة")
WHO = re.compile(r"\bشكون\b[^؟?]*(?:دار|مول|مسير|المسؤول|تورط|ورا\b|وراء|كتعرف|قتل|سرق)")   # viewers must not name a culprit
VERDICT = re.compile(r"\b[وف]?(?:ال)?(?:حكم\w*|تحكم\w*|دانت\w*|أدانت\w*|قضات|مدان)\b|(?:سجن|حبس)\w* (?:ل)?نافذ|(?:سنين|سنوات|عام|شهر|أشهر)(?: ديال)? (?:ال)?(?:سجن|حبس)")
JUDGED = re.compile(r"\b[وف]?(?:أدانت|أدانته|أدين|أدينت|إدانة|إدانته|مدان|مدانا|أيدت|تؤيد|حكمت|قضت|قضى)\b|(?:المؤبد|الإعدام)\s+(?:ل|في حق|فحق|بحق)|(?:سجنا|حبسا) نافذ")
JADAL = re.compile(r"\b[وفبل]{0,2}(?:ال)?(?:جدل|ضجة|ضجّة|انقسام|مقسومين|مقسومة)\b|شعل\w*\s+(?:مواقع|الفايسبوك|الفيسبوك)|حرب كلامية")
_HOOK = {"type": "OBJECT",
         "properties": {k: {"type": "STRING", **({"enum": list(HOOK_TYPES)} if k == "type" else {})} for k in HOOK_KEYS},
         "required": list(HOOK_KEYS), "propertyOrdering": list(HOOK_KEYS)}
_SCENE = {"type": "OBJECT", "properties": {"part": {"type": "INTEGER"}, "show": {"type": "STRING"}, "text": {"type": "STRING"}},
          "required": ["part", "show", "text"], "propertyOrdering": ["part", "show", "text"]}
# Order matters: facts, angle and hooks first, then the script that uses them.
_W = {**{k: {"type": "STRING"} for k in ("title_ar", "title_fr", "title_en", "city", "angle", "weak", "best_why", "script", "context", "unclear", "official")},
      "facts": {"type": "ARRAY", "items": {"type": "STRING"}}, "hooks": {"type": "ARRAY", "items": _HOOK}, "best": {"type": "INTEGER"},
      "scenes": {"type": "ARRAY", "items": _SCENE}, "viral": _V,
      "scope": {"type": "STRING", "enum": list(SCOPES)}}
_W_ORDER = ["title_ar", "title_fr", "title_en", "city", "scope", "facts", "angle", "weak", "hooks", "best", "best_why", "script", "scenes", "viral", "context", "unclear", "official"]
WRITE_SCHEMA = {"type": "OBJECT", "properties": _W, "required": _W_ORDER, "propertyOrdering": _W_ORDER}
THIN = """[تنبيه مهم: ما عندنا غير العنوان، التفاصيل ما كايناش. السكربت يكون قصير: من 40 حتى 70 كلمة، 3 مقاطع، غير باللي
مكتوب هنا لتحت، والقاعدة ديال 90 كلمة ما كتطبقش. قول فالسكربت بلي التفاصيل مازال ما خرجاتش.]

"""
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
        quota = m.get("quota") or 0
        for it in st["items"]:  # article texts are for Gemini only, the page does not show them
            it.pop("note", None)
            for s in it["sources"]:
                s.pop("text", None)
        return {"items": st["items"],
                "scan": {"ready": self.ready(), "sources": SOURCE_NAMES, "checked": m.get("checked", 0), "error": m.get("error", ""), "fails": m.get("fails", []),
                         "quota": quota if quota > time.time() else 0}}  # when the Gemini quota is back, 0 = not used up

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
                it["nums"] = _script_nums(it)
                it["accused"] = _accused(it)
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
    def check(self, force: bool = False) -> dict:
        """Reads the sources, keeps and writes the new stories. Returns {"new": [stories], "seen": articles read}.
        force: asked by hand, the new articles do not wait."""
        if not self.ready():
            raise RuntimeError("Gemini ma mrbotch")
        with self.check_lock:
            quota = None  # None: Gemini was not called, the last answer stands
            try:
                out, err = self._check(force), ""
                quota = out["quota"]
            except GeminiQuota as e:
                out, err, quota = None, str(e), e.until
            except Exception as e:
                traceback.print_exc()
                out, err = None, (str(e) or e.__class__.__name__)[:300]
            with self.lock:
                st = self.load()
                st["scan"].update(checked=time.time(), error="" if quota else err)
                if quota is not None:
                    st["scan"]["quota"] = quota
                self.save(st)
            if err:
                raise GeminiQuota(quota) if quota else RuntimeError(err)
            return out

    def _check(self, force: bool) -> dict:
        with self.lock:
            st = self.load()
            seen, picked = set(st["seen"]), st["scan"].get("picked", 0)
        arts, fails = [], []
        with ThreadPoolExecutor(12) as ex:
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
        if not force and len(fresh) < PICK_MIN and time.time() - picked < PICK_WAIT:
            fresh = []  # read again at the next scan
        new, quota = [], None
        for k in range(0, len(fresh), BATCH):
            part = fresh[k:k + BATCH]
            new += self._pick(part)
            with self.lock:  # saved after each batch: a stop in the middle does not read them twice
                st = self.load()
                st["seen"] = (st["seen"] + [a["key"] for a in part])[-8000:]
                st["scan"]["picked"] = time.time()
                self.save(st)
        with self.lock:  # new ones first, then those left from the last scans, strongest first
            st = self.load()
        todo = [x for x in st["items"] if _due(x)]
        day = int((time.time() - 8 * 3600) // 86400)  # the quota starts again at 08:00 UTC (midnight in California, winter)
        done = st["scan"].get("writes", 0) if st["scan"].get("day") == day else 0
        ids = {x["id"] for x in new}
        todo.sort(key=lambda x: (x["id"] not in ids, not x.get("stale"), -x["score"], -x["created"]))
        updated = 0
        if fresh:
            quota = 0
        for it in todo[:max(0, min(WRITE_MAX, WRITE_DAY - done))]:
            done += 1
            try:
                self.write(it["id"], auto=True)
                quota = 0
                updated += bool(it.get("stale"))
            except GeminiQuota as e:  # the rest waits for the quota
                quota = e.until
                done -= 1
                break
            except Exception as e:
                print("info write:", e, flush=True)
        with self.lock:
            st = self.load()
            st["scan"].update(day=day, writes=done, fails=fails)  # fails: sources that did not answer, seen in /api/info
            self.save(st)
            items = {x["id"]: x for x in st["items"]}
        return {"new": [items[x["id"]] for x in new if x["id"] in items], "seen": len(fresh), "updated": updated, "quota": quota}

    def _pick(self, arts: list[dict]) -> list[dict]:
        lines = []
        for n, a in enumerate(arts):
            when = datetime.fromtimestamp(a["when"], MOROCCO).strftime("%d/%m %H:%M")
            lines.append(f"{n}. [{a['source']}، {when}] {a['title']}" + (f" — {a['text'][:300]}" if a["text"] else ""))
        with self.lock:
            old = [x for x in self.load()["items"] if x["created"] > time.time() - 48 * 3600]
        known = "\n".join(f"{x['id']}: {x['title_ar'] or x['title']}" for x in old[-150:]) or "(لا شيء)"
        out = gemini_json(self.key, lite_first(self.models), PICK.format(now=now_str(), viral=VIRAL),
                          [{"text": "الأخبار:\n" + "\n".join(lines) + "\n\nالقصص المحفوظة:\n" + known}], PICK_SCHEMA,
                          temperature=0.1, timeout=150)
        new = []
        for s in out.get("stories") or []:
            srcs, v = [], s.get("viral")
            for i in s.get("items") or []:
                try:
                    a = arts[int(i)]
                except (TypeError, ValueError, IndexError):
                    continue
                srcs.append({"name": _name(a), "title": a["title"], "link": a["link"], "when": a["when"], "text": a["text"][:600]})
            if not srcs:
                continue
            match = str(s.get("match") or "").strip()
            viral, score = _viral(v, min(x["when"] for x in srcs))
            if match and self._add_sources(match, srcs, viral.get("day", "")):
                continue
            if _past(viral.get("day"), min(x["when"] for x in srcs)):
                continue
            city = _city(s.get("city"))
            scope = _scope(s.get("scope"), city)
            if score < (FES_MIN if scope == "fes" else MIN_SCORE) or not str(s.get("title") or "").strip():
                continue
            dup = self._similar(str(s["title"]))
            if dup and self._add_sources(dup, srcs, viral.get("day", "")):
                continue
            new.append(self._new(str(s["title"]), srcs, score, scope, s.get("cat"), "web", viral, city))
        return new

    def _new(self, title: str, srcs: list[dict], score: int, scope, cat, source: str, viral: dict | None = None, city: str = "") -> dict:
        it = {"id": uuid.uuid4().hex[:10], "source": source, "status": "new", "created": time.time(),
              "first": min(x["when"] for x in srcs), "title": _clean(title, 300), "score": score, "viral": viral or {},
              "city": city, "scope": _scope(scope, city), "cat": cat if cat in CATS else "autre",
              "sources": srcs[:12], "written": False, "facts": [], **{k: "" for k in SHEET}}
        with self.lock:
            st = self.load()
            st["items"].append(it)
            self.save(st)
        return it

    def _add_sources(self, iid: str, srcs: list[dict], day: str = "") -> bool:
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
            if day > ((it.get("viral") or {}).get("day") or ""):  # something new happened: the story is new again
                it["viral"] = {**(it.get("viral") or {}), "day": day}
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

    def write(self, iid: str, auto: bool = False) -> dict:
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
        if it.get("city"):
            texts.insert(0, f"[المكان: {it['city']}]")
        thin = depth < 500  # only titles: a long script would be filled with invented details
        out = gemini_json(self.key, lite_first(self.models) if auto else self.models, WRITE.format(now=now_str(), viral=VIRAL),
                          [{"text": (THIN if thin else "") + "\n\n---\n\n".join(texts)}],
                          WRITE_SCHEMA, temperature=0.3, timeout=150)
        with self.lock:
            st = self.load()
            cur = self._get(st, iid)
            cur.update(_hooks(out, "\n".join(texts)))
            for k in SHEET:
                if k == "hook":  # the best of the 3, set by _hooks
                    continue
                cur[k] = _clean(out.get(k, ""), 3000 if k == "script" else 600, keep_lines=k == "script")
            cur["script"] = _part1(re.sub(r"\s*(المقطع\s*\d+\s*:)", r"\n\1", _unnamed(cur["script"])).strip(), cur)  # one part per line
            cur["scenes"] = _scenes(out)
            cur["city"] = _city(out.get("city")) or cur.get("city", "")  # the whole article says it better than the headline
            cur["scope"] = _scope(out.get("scope") or cur["scope"], cur["city"])
            cur["known"] = _known("\n".join(texts))
            cur["nums"] = _script_nums(cur)
            cur["court"] = _court("\n".join(texts))
            cur["accused"] = _accused(cur)
            viral, score = _viral(out.get("viral"), cur["first"])
            if viral:  # judged again with the whole text of the articles
                cur["viral"], cur["score"] = viral, score
            cur["facts"] = [f for f in (_clean(x, 300) for x in out.get("facts") or []) if f][:10]
            if cur["written"]:
                cur["refreshed"] = time.time()  # written again (new details or by hand)
            cur["written"], cur["written_at"] = True, time.time()
            cur["stale"] = cur["edited"] = False
            cur["thin"] = thin  # the presenter must read the article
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


def _readable(s: dict) -> bool:
    """The page of this source can be read (Google News links cannot)."""
    return bool(s["link"]) and "news.google.com" not in s["link"]


def _old_thin(it: dict) -> bool:
    """Sheet written from a title only, before the 3 hooks (22/12/2026): Gemini filled it with invented details."""
    return bool(it.get("thin")) and "hooks" not in it


def _due(it: dict) -> bool:
    """Sheet to write by itself: never written, or new details on a story that matters."""
    if it["status"] in ("skip", "done"):
        return False
    if it["status"] != "pick" and _past((it.get("viral") or {}).get("day"), it["first"]):
        return False  # no longer news: the button in the page still writes it
    if not it["written"]:
        return True
    if it.get("thin") and it.get("stale") and not it.get("edited") and any(_readable(s) for s in it["sources"]):
        return True  # it had only the headline, and now there is an article
    return bool((it.get("stale") or _old_thin(it)) and not it.get("edited")
                and (it["status"] == "pick" or it["score"] >= REWRITE_SCORE)
                and time.time() - it.get("written_at", 0) >= REWRITE_EVERY)


# Numbers in letters, in Arabic and Darija, spelled the way _plain leaves them (no hamza, final ta marbuta written as ha).
_UNITS = {"ثلاثه": 3, "ثلاث": 3, "تلاته": 3, "تلات": 3, "تلت": 3, "اربعه": 4, "اربع": 4, "ربعه": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6, "ستت": 6,
          "سبعه": 7, "سبع": 7, "ثمانيه": 8, "ثماني": 8, "ثمان": 8, "ثمنيه": 8, "تمنيه": 8, "تمن": 8, "تسعه": 9, "تسع": 9, "تسعود": 9,
          "عشره": 10, "عشر": 10, "عشرت": 10, "واحد": 1, "احد": 1, "احدي": 1, "اثنان": 2, "اثنين": 2, "اثنا": 2, "اثني": 2, "تنين": 2, "جوج": 2,
          "حداش": 11, "طناش": 12, "تلطاش": 13, "تلتاش": 13, "ربعطاش": 14, "خمسطاش": 15, "ستاش": 16, "سطاش": 16, "سبعطاش": 17, "تمنطاش": 18, "تسعطاش": 19}
_TENS = {w + end: n for w, n in (("عشر", 20), ("ثلاث", 30), ("تلات", 30), ("اربع", 40), ("ربع", 40), ("خمس", 50), ("ست", 60), ("سبع", 70), ("ثمان", 80),
                                 ("تمان", 80), ("تمن", 80), ("تسع", 90)) for end in ("ين", "ون")}
_HUNDREDS = {"مائه": 100, "ميه": 100, "مئه": 100, "ميا": 100, "مائتين": 200, "مائتي": 200, "مئتين": 200, "مئتي": 200, "ميتين": 200, "ميتاين": 200}
_HUNDREDS |= {w + h: n * 100 for w, n in (("ثلاث", 3), ("تلت", 3), ("اربع", 4), ("ربع", 4), ("خمس", 5), ("ست", 6), ("سبع", 7), ("ثمان", 8), ("ثماني", 8), ("تمن", 8), ("تسع", 9))
              for h in ("مائه", "ميه", "مئه")}
_SCALES = {"الف": 1000, "الاف": 1000, "الفا": 1000, "الفين": 2000, "الفي": 2000, "مليون": 10**6, "ملايين": 10**6, "مليونا": 10**6, "مليونين": 2 * 10**6,
           "مليار": 10**9, "ملايير": 10**9, "مليارات": 10**9, "مليارين": 2 * 10**9, "mille": 1000, "million": 10**6, "millions": 10**6, "milliard": 10**9, "milliards": 10**9}
_WORDS = {**_UNITS, **_TENS, **_HUNDREDS, **_SCALES}
_TOKEN = re.compile(r"\d+(?:[.,]\d+)?|[^\W\d]+|[^\w\s]")


def _plain(text: str) -> str:
    text = re.sub(r"[\u064b-\u0652\u0670\u0640]", "", text).translate(str.maketrans("أإآٱىة٠١٢٣٤٥٦٧٨٩٫", "ااااي" + "ه0123456789."))
    text = re.sub(r"\b(?:في?\s*|ب)ال(?:مائه|مئه|ميه)\b", "%", text)  # "per cent" is not the number 100
    return re.sub(r"(?<=\d)[.,\s\u00a0\u202f](?=\d{3}(?!\d))", "", text)


def _numbers(text: str) -> dict[float, str]:
    """The numbers of a text, in digits or in letters, as {value: how it is written}. "10 آلاف", "عشرة آلاف" and "10.000" are all 10000."""
    res, cur, group, last, said = {}, 0.0, 0.0, 0, []  # cur = finished thousands and millions, group = under a thousand

    def close():
        nonlocal cur, group, last, said
        if said:
            res.setdefault(round(cur + group, 3), " ".join(said))
        cur, group, last, said = 0.0, 0.0, 0, []

    for tok in _TOKEN.findall(_plain(text).lower()):
        bare = tok[1:] if tok[0] == "و" and len(tok) > 3 else tok
        joined = bare != tok
        if bare not in _WORDS:  # "l khamsa", "al khamsa"
            bare = next((w for w in (bare[1:], bare[2:], bare[3:]) if w in _WORDS and re.fullmatch(r"[لبف]?(?:ال|ل)?", bare[:len(bare) - len(w)])), bare)
        if tok[0].isdigit():
            close()
            group, last, said = float(tok.replace(",", ".")), 1, [tok]
        elif bare in _SCALES:
            n = _SCALES[bare]
            if not said and bare in ("الاف", "ملايين", "ملايير", "مليارات", "millions", "milliards"):
                continue  # "thousands of people": no number
            if said and not joined and last <= 100:
                cur, group = cur + group * n, 0.0
            else:
                if last < 1000:
                    close()
                cur += n
            last, said = max(1000, n), said + [tok]
        elif bare in _HUNDREDS:
            n = _HUNDREDS[bare]
            if said and not joined and last == 1 and n == 100 and 3 <= group <= 9:
                group *= 100
            else:
                if last < 1000 or not joined:
                    close()
                group += n
            last, said = 100, said + [tok]
        elif bare in _TENS:
            if not (joined and said and (last >= 100 or (last == 1 and group % 100 < 10))):
                close()
            group, last, said = group + _TENS[bare], 10, said + [tok]
        elif bare in _UNITS:
            n = _UNITS[bare]
            if n == 10 and said and not joined and last == 1 and group % 100 < 10:
                pass  # 15 = "five ten"
            elif not (joined and said and last >= 100):
                close()
            group, last, said = group + n, 1, said + [tok]
        else:
            close()
    close()
    return res


def _known(source: str) -> list[float]:
    """The numbers written in the articles. A decimal may be said rounded."""
    source = re.sub(r"(\d{4}-\d\d-\d\d) \d\d:\d\d\]", r"\1]", source)  # the hour of the article is not a fact
    known = set(_numbers(source))
    known |= {float(f(x)) for x in known if x % 1 for f in (int, round)} | {int(x) + 1.0 for x in known if x % 1}
    return sorted(known)


def _unsure(text: str, known) -> list[str]:
    """The numbers of a text that are not in the articles: "350", or "45 (khamsa w arba3in)" when it is in letters. One and two are ordinary words («جوج», «واحد»): not checked."""
    text = re.sub(r"المقطع\s*\d+\s*:", ". ", text)
    known = set(known)
    return [how if how[0].isdigit() else f"{n:g} ({how})" if n < 10**6 else how for n, how in _numbers(text).items() if n > 2 and n not in known]


def _script_nums(it: dict) -> list[str]:
    """Numbers to check in the script and in the big texts of the screen."""
    if "known" not in it:  # written before 25/12/2026
        return []
    return _unsure("\n".join([it.get("script") or "", *(x.get("text") or "" for x in it.get("scenes") or [])]), it["known"])


def _court(source: str) -> str:
    """What the articles say of a judgement: "" = none, "first" = one that can still change, "final"."""
    return "" if not JUDGED.search(source) else "first" if FIRST.search(source) else "final"


def _accused(it: dict) -> list[str]:
    """Everybody is innocent until proven guilty: the sentences of the script and the screen texts that make somebody guilty before a
    final judgement. "ابتدائي" in the list = the script tells a judgement and does not say that it is not the last one."""
    court, script = it.get("court", ""), re.sub(r"المقطع\s*\d+\s*:", "\n", it.get("script") or "")
    if court == "final":
        return []
    bad = []
    first = next((x.strip() for x in script.split("\n") if x.strip()), "")
    if ARREST.search(first) and PERSON.search(first) and not SUSPECT.search(first) and not (court and VERDICT.search(first)):
        bad.append(first)
    case = SUSPECT.search(script) or ARREST.search(script) or court
    if case:
        bad += [x.strip() for x in re.findall(r"[^.!؟?\n]*[؟?]", script) if WHO.search(x)]
    for x in [*re.split(r"[.!؟?\n]+", script), *(x.get("text") or "" for x in it.get("scenes") or [])]:
        x = x.strip()
        told = court and VERDICT.search(x)  # "the court gave him 5 years because he killed" is the judgement, not our word
        if x and not any(x in b for b in bad) and (GUILTY.search(x) or ACCUSE.search(x) and not SUSPECT.search(x) and not told):
            bad.append(x)
    if court == "first" and VERDICT.search(script) and not FIRST.search(re.sub(r"(?:ال)?محكمة\s+(?:ال)?ابتدائية", "", script)):  # the name of the court says nothing to people
        bad.append("ابتدائي")
    return bad


SAY_MAX = 10  # words


def h_words(say: str) -> list[str]:
    return re.findall(r"\w+", say)


JADAL_ONLY = "البداية ما لقات غير الجدل، وما فيها حتى حدث. ما تصوروهش هكا."


def _hooks(out: dict, source: str) -> dict:
    """The 3 hooks, checked. best is an index in hooks (-1 = none), hook is the spoken text of the best one.
    nums: numbers of the hook not written in the articles, in digits or in letters: the page asks to check them.
    one: no second fact after the hook."""
    known = _known(source)
    hooks, best, jadal = [], -1, False
    try:
        want = int(out.get("best") or 0) - 1
    except (TypeError, ValueError):
        want = 0
    for n, h in enumerate((out.get("hooks") or [])[:3]):
        h = {k: _unnamed(_clean(h.get(k), 300)) for k in HOOK_KEYS} if isinstance(h, dict) else {}
        if h.get("say") and h["type"] in HOOK_TYPES:
            if JADAL.search(f"{h['say']} {h['screen']} {h['next']}"):  # never offered (user's rule)
                jadal = True
                continue
            if n == want:
                best = len(hooks)
            if FILLER.search(h["next"]) or NOFACT.search(h["next"]):
                h["next"] = ""
            h["one"] = not h["next"]  # only one fact at the start: the page asks for a second one
            said = f"{h['say']} {h['screen']} {h['next']}"
            h["care"] = _court(source) != "final" and bool(GUILTY.search(said) or ACCUSE.search(said) and not SUSPECT.search(said) and not JUDGED.search(source))
            h["nums"] = _unsure(f"{h['say']}\n{h['screen']}\n{h['next']}", known)
            hooks.append(h)
    if hooks and best < 0:
        best = 0
    asked = best
    good = [i for i, h in enumerate(hooks) if not _cold(h["say"]) and not h["care"]]  # not the procedure, no accusation
    short = [i for i in good if len(h_words(hooks[i]["say"])) <= SAY_MAX]  # direct: said in 3 seconds
    if hooks and best not in (short or good):
        best = (short or good or [best])[0]
    return {"hooks": hooks, "best": best, "hook": hooks[best]["say"] if hooks else "",
            "best_why": _clean(out.get("best_why"), 300) if hooks and best == asked else "", "weak": "" if hooks else _clean(out.get("weak"), 300) or (JADAL_ONLY if jadal else "")}


def _day(v) -> str:
    """YYYY-MM-DD, or "" when it is not a date or is in the future."""
    try:
        d = datetime.strptime(str(v or "").strip()[:10], "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return ""
    return d if d <= now_str()[:10] else ""


FES = re.compile(r"(?<!\w)[وب]?(?:فاس|مكناس|تازة|تاونات|صفرو|[إا]فران|الحاجب|بولمان|مولاي يعقوب|[أا]زرو|ميسور|غفساي|تيسة|[إا]يموزار|زرهون)(?!\w)")


def _city(v) -> str:
    """The place, by its name alone: «بمدينة طنجة» gives «طنجة». "" = the whole country, or not said."""
    s = re.sub(r"\(.*?\)|[«»\"'.،,:؛]", " ", str(v or ""))
    s = re.sub(r"\A\s*(?:(?:في|قرب)\s+|[بفل])?(?:(?:ال)?(?:مدينة|إقليم|اقليم|عمالة|جهة|جماعة|دوار|ضواحي|نواحي|منطقة)\s+)+", "", s)
    s = " ".join(s.split())
    return "" if len(s) > 30 or s in ("المغرب", "المملكة", "المملكة المغربية", "كل المغرب", "المغرب كله", "المغرب كامل") else s


def _scope(scope, city: str) -> str:
    """The stories of Fès-Meknès have their own place in the day's choice: a town of the region decides, whatever Gemini answered."""
    return "fes" if FES.search(city) else scope if scope in SCOPES else "maroc"


def _past(day, first: float) -> bool:
    """The story is not new: it happened before yesterday. Date not known: the date of the oldest source."""
    day = _day(day) or datetime.fromtimestamp(first, MOROCCO).strftime("%Y-%m-%d")
    return day < (datetime.now(MOROCCO) - timedelta(days=1)).strftime("%Y-%m-%d")


def _viral(v, first: float) -> tuple[dict, int]:
    """Points given by Gemini, checked, and the score out of 10 (added here, not by Gemini). first = date of the oldest source."""
    if not isinstance(v, dict):
        return {}, 0
    pts = {}
    for k, top in POINTS.items():
        try:
            pts[k] = max(0, min(top, int(v.get(k) or 0)))
        except (TypeError, ValueError):
            pts[k] = 0
    past = _past(v.get("day"), first)
    pts["fresh"] = int(not past)
    how = v.get("open") if v.get("open") in OPENS else ""  # "" = judged before this rule: no limit
    if how in USEFUL and pts["people"] == 3:
        pts["shock"] = POINTS["shock"]
    dry, total = v.get("dry") is True, sum(pts.values())
    top = OLD_MAX if past else DRY_MAX if dry else OPEN_MAX if how == "walou" else 10
    return {**pts, "dry": dry, "open": how, "day": _day(v.get("day")), "why": _clean(v.get("why"), 300)}, max(1, min(total, top))


def _cold(say: str) -> bool:
    """A hook that opens on the procedure, the date, the source or a "wach" question: those reels lost 52 to 66% of people in
    3 seconds. Also "chnou wa9e3?" with no event after it, or with a procedure or a court in the question or after it."""
    say = say.strip(' "«')
    m = re.match(r"شنو\s+واقع\b", say)
    if m:
        *where, event = re.split(r"[؟?:]", say[m.end():], maxsplit=1)
        event = event.strip()
        return (len(re.findall(r"\w+", event)) < 3 or bool(COLD.match(event))
                or bool(where and re.search(r"محكمة|وزارة|النيابة|القضاء", where[0])))
    return bool(COLD.match(say))


def _unnamed(text: str) -> str:
    """The source by name becomes SOME, said once in the text (the next ones are taken out)."""
    text = NAMED.sub(SOME, text)
    head, sep, rest = text.partition(SOME)
    if sep:
        rest = re.sub(r"[ \t]*[،,]?[ \t]*" + SOME + r"(?=[ \t]*[،,.؛؟?!\n]|\Z)", "", rest)
        rest = re.sub(r"(المقطع\s*\d+\s*:)\s*[،,]\s*", r"\1 ", rest)
    return head + sep + rest


def _parts(script: str, second: str) -> str:
    """The script in numbered parts when Gemini forgot the numbers (3 of 11 on 25/12/2026): the hook, the facts, then the question and the
    goodbye. second = the second sentence of the hook, "" when it has none."""
    s = [x for x in re.split(r"(?<=[.!؟])\s+", " ".join(script.split())) if x]
    if "المقطع" in script or len(s) < 4:
        return script
    words = lambda t: set(re.findall(r"\w{3,}", t))
    k = 2 if len(words(second) & words(s[1])) * 2 > len(words(second)) else 1
    end = next((i for i in range(len(s) - 1, k, -1) if s[i].endswith("؟")), len(s) - 1)
    mid = s[k:end]
    n = min(3, len(mid))
    groups = [s[:k], *(mid[len(mid) * i // n:len(mid) * (i + 1) // n] for i in range(n)), s[end:]]
    return "\n".join(f"المقطع {i}: {' '.join(g)}" for i, g in enumerate(groups, 1))


def _part1(script: str, it: dict) -> str:
    """Part 1 is exactly the chosen hook and its second sentence, also when Gemini changed a word or _hooks chose another one."""
    if not it["hooks"]:
        return _parts(script, "")
    h = it["hooks"][it["best"]]
    script = _parts(script, h["next"])
    first = ("المقطع 1: " + h["say"] + " " + h["next"]).strip()
    return re.sub(r"\Aالمقطع\s*1\s*:[^\n]*", lambda _: first, script)


def _scenes(out: dict) -> list[dict]:
    """What the screen shows from part 2 on (part 1 = the shot of the hook), one line per part."""
    res = {}
    for x in out.get("scenes") or []:
        if not isinstance(x, dict) or not str(x.get("part", "")).isdigit():
            continue
        n, show = int(x["part"]), _clean(x.get("show"), 300)
        if 2 <= n <= 8 and show:
            res.setdefault(n, {"part": n, "show": show, "text": _clean(x.get("text"), 60)})
    return [res[n] for n in sorted(res)]


def _source_text(s: dict) -> str:
    """Text of the article page, else the RSS excerpt. Google News links are not read."""
    body = s.get("text", "")
    if _readable(s):
        try:
            body = page_text(s["link"]) or body
        except Exception:
            pass
    return body


# Start of the readers' comments (WordPress and similar). They are not facts: a script once took its question from one.
COMMENTS = re.compile(r"""(?is)<(?:div|section|ol|ul|h2|h3|li)\b[^>]*\b(?:id|class)\s*=\s*["'](?:[^"']*[\s_-])?"""
                      r"""(?:comments|comments-title|comments-area|comment-list|commentlist|comments-head)(?=["'\s])""")


def page_text(url: str) -> str:
    """Main text of a news page: the <p> paragraphs (enough for Moroccan news sites), else og:description."""
    r = net.get(url, timeout=20, follow_redirects=True, headers=UA)
    r.raise_for_status()
    doc = r.text
    doc = re.sub(r"(?is)<(script|style|noscript|header|footer|nav|aside|form)\b.*?</\1>", " ", doc)
    m = COMMENTS.search(doc)
    if m and len(re.findall(r"(?i)<p\b", doc[:m.start()])) >= 2:  # never cut the article itself
        doc = doc[:m.start()]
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

