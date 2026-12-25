# SaisPress Studio: handoff

Last update: 2026-12-25. Read this first in a new conversation, then `README.md`.

## What the app is
Web app for the SaisPress team, in `studio/` (FastAPI), with a page in Darija, Arabic and French.
- Start on the PC: `start.bat` (http://127.0.0.1:8765).
- Live for the team: https://studio.saispress.com (GitHub Actions, see "Hosting on saispress.com" below).
- Online from the PC: `start-online.bat` starts the app and a Cloudflare quick tunnel. The link is random at each start and is saved in `ONLINE-URL.txt`. A login with `STUDIO_PASSWORD` from `.env` is required (8+ characters).
- After any code change, close the `start-online.bat` window and start it again.

## Tabs
Since 2026-12-20 (user's request, pushed as ccd3a79; live since run #123 on 2026-12-20 ~23:30 UTC, after #120 was cancelled at the user's request) there are 3 tabs, in this order:
- **Site** (`data-tab="site"`): the bot cards (section `#news`) with only the Site part, plus a button «Maqal jdid» that
  opens the free article (section `#article`, the old Site tab; «Rje3» comes back).
- **Insta** (`data-tab="insta"`): the same cards with only the Instagram part. The old Instagram/Site switch (`.seg`)
  is hidden: the tab chooses the part (`TABS` and `showTab` in index.html). An old saved tab "news" opens Site.
- **Akhbar** (`data-tab="info"`): the Info tab under a new name (labels only; ids, API and `?tab=info` unchanged).
Reel, Cover and Events were removed the same day (user's request): their pages, APIs (`/api/reel/*`, `/api/cover/*`,
`/api/events*`), `studio/events.py`, `studio/covermaker.py`, `vendor/montage_bot`, `yt-dlp` and the `YTDLP_COOKIES`
env. The code is in git history (commit a6a6486 and before). Push notifications moved from `events.py` to
`studio/push.py` (same VAPID key, checked: phones already subscribed keep working); the on/off card is now in the
Akhbar (Info) tab, and `/api/info` gives `push_key`. `_events.json` is no longer kept between runs.

Notes below by part (older notes on removed tabs were shortened).
- **Site / Insta** (one "Akhbar" tab before 2026-12-20): cards from the news bot, read from `https://saispress.com/api/bot/cards` (kept 3 days on the site). Two parts:
  - Instagram: publishes the cover with the Graph API (`IG_ACCESS_TOKEN`; the user ID is found by itself), then gives the 9:16 story and the sticker link.
  - Site: shows the 16:9 photo that will be published, with a "Tswira khra" button to send another photo. It publishes the article, then gives the Facebook post with the short link.
  - What was published is kept in `data/_published.json`.
- **Viral**: removed on 2026-12-05 at the user's request (not useful). Code is in git history before that date
  (`studio/viral.py`, commit 9763955).
- **Upscale**: tab removed on 2026-12-06 (user's request). Now a button «Upscale ×2» next to each photo upload:
  Akhbar > Site (own photo, or the card photo through `/api/news/upscale`), Site (`sImg`) and Cover. The page sends the
  photo to `/api/upscale`, gets the bigger JPEG back and uses it in place of the first one (`upscaleFile` in index.html).
  Photos over 2 MP are refused (`MAX_INPUT_PIXELS`). Tested on the PC in the three places.
- **Reel**, **Cover**, **Events**: removed on 2026-12-20, see above. If the user wants them back, restore from git
  (a6a6486): Reel needs `vendor/montage_bot` and `yt-dlp`; Cover needs `studio/covermaker.py`.
- **Info** (shown as «Akhbar» since 2026-12-20; 2026-12-06, user's request): a news show in Darija by our presenter, like the Instagram pages
  `inidnews` (449k: presenter on camera, 1 or 2 stories per reel, caption = title AR/FR/EN + "المصادر: ...") and
  `hamza.elouali.elalami` (116k: face cam, short hook captions with 🚨, crime/security, Fès, prices). The tab gives the
  presenter each story with its details before he records, and fast (before those pages).
  - `studio/info.py`: `SOURCES` = 11 RSS (checked from the PC; Le360, Alyaoum24, SNRTnews, Medias24, Le Desk, Chouftv
    refuse or have no feed) + 16 local papers + 12 Google News feeds, 8 of them one per region (see 2026-12-25, "Any town").
    Every 10 min (loop starts 60 s after the app), articles of the last 24 h not read yet go to Gemini by 30 (`PICK`): it
    groups them by story, gives `score` 1-10, `city`, `scope` fes/maroc/monde, `cat`, and `match` = id of a story already
    kept (then only the sources are added). Kept: score >= 8 whatever the town (`MIN_SCORE`), 7 for fes (`FES_MIN`).
  - Sheet (`WRITE`, `write()`): reads up to 4 article pages (`page_text`: the `<p>` of the page; Google News links are
    not read, only their title), Gemini writes hook, Darija script, facts, context, unclear, official, title_ar/fr/en.
    `thin` = less than 500 characters of text (only titles): the page tells the presenter to read the article.
    12 sheets per scan at most (new ones first, then those left).
  - API: `GET /api/info`, `POST /api/info` (link/text, job), `POST /api/info/{id}` (status new/pick/done/skip, script...),
    `POST /api/info/{id}/write` (job), `DELETE /api/info/{id}`, `POST /api/info-check` (job). Push for score >= 8 with
    `EVENTS.notify(..., url="/?tab=info")` (same subscriptions as Events). `_info.json` added to the worker state.
  - Tested on the PC with the real Gemini: first scan kept 33 stories (e.g. Sidi Ifni bus 10/10 with 9 sources,
    script in Darija, the gap between 9 and 10 dead noted in "unclear"); second scan 25 min later read 30 articles in
    69 s and made 1 new story, the others were merged. A Hespress link added by hand gave a full sheet. Page checked at
    375 px (no sideways scroll) and on desktop.
  - The first prompt gave scripts in fus7a: the WRITE prompt now has Darija words, banned fus7a phrases and an example.
    Scripts are much better but still have some fus7a: the presenter must read the script before recording.
  - MAP (checked 2026-12-08): the Arabic feed `mapexpress.ma/ar/feed` works and its article pages are read in full
    (3000+ characters). MAP in French has no working feed (`mapexpress.ma/fr/feed` empty, `mapnews.ma/fr/rss.xml`
    old), so French MAP news only come through Google News, with the title alone.
  - Live: commit a6a6486 pushed on 2026-12-08 22:14 UTC. A dispatched run takes the commit of the moment it is
    dispatched, so the pending #36 (dispatched 21:50) still had cf19651. Fix used: "Run workflow" on main started #37,
    which replaced the pending #36 (concurrency group) without stopping the running one. A scheduled run (#35) shows
    its creation time in the list, not when it really started (it waited for the run before it).
    Do not poll the GitHub API without a token in a loop: it hit the rate limit (60 per hour).
  - State on 2026-12-12 14:12 UTC (read from /api/info in Chrome):
    - 453 stories in 3.5 days (70, 171, 143, 69 per day), all with a sheet. Scores: 6 = 55, 7 = 205, 8 = 167,
      9 = 24, 10 = 2. 199 are `thin` (Google News titles only).
    - No story picked, done or skipped, none added by hand: the team has not used the tab yet.
    - Too many: about 150 a day, and with 167 stories at 8, the push (score >= 8) could send about 50 notifications
      a day to every phone.
    - Last scan (14:03 UTC) error "Gemini HTTP 404". Checked from the PC the same day: `gemini-3.5-flash` and
      `gemini-3.6-flash` answer 429 (quota of the key used up, most likely by Info), `gemini-3.1-flash` is 404 (does
      not exist), `gemini-2.5-flash` and `gemini-2.5-flash-lite` are 404 ("no longer available to new users").
      `gemini-flash-latest`, `gemini-3.5-flash-lite` and `gemini-flash-lite-latest` answer. The old code showed only
      the last model's error (404), which hid the 429.
  - Script prompt (2026-12-20, text given by the user): `WRITE` in `info.py` now asks for a facecam script in the
    "HugoDécrypte" style: Moroccan Darija in Arabic letters, 50-55 s (130-150 words), 5 or 6 parts «المقطع 1: ...»
    one per line (`write()` puts each part on its own line), a short hook ending with a curiosity question, sources
    named lightly inside the text ("حسب جريدة..."), presumption of innocence and first-instance vs final judgments,
    banned phrases ("خبر جديد", "والنتيجة؟", "والحكم؟", "ردوا بالكم"), ending with a question and «تهلاو!».
    Fields stay the same: hook = part 1, facts = confirmed facts, unclear = what to check before recording.
    Gemini gets up to 5 sources, newest first, each with its date; the page shows each source's date too.
    Gemini does not search the web: it only uses the articles Studio read (the user's text asked for research; the
    scan of 15 feeds plays that role). Tested on the Sidi Ifni story (12 sources): 6 parts, «تهلاو!», 110 words
    (a bit under 130) and still some fus7a words: the presenter must reread. Old sheets keep the old style until
    they are written again.
  - Update on «Qelleb» (2026-12-20, user's request): when a scan finds new articles about a story already written,
    the sources are added and the story is marked `stale`; the same scan writes the sheet again (before older
    unwritten stories, within `WRITE_MAX`), sets `refreshed`, and the page shows a «Tafasil jdad» badge and the
    count in the scan message. A script changed by hand (`edited`) is never overwritten: the page says new details
    came and «3awed kteb» adds them. Stories marked done or skipped are not rewritten.
  - Fixed on 2026-12-12 (pushed with ccd3a79 on 2026-12-20):
    - Default `GEMINI_MODELS` in `app.py`: `gemini-3.5-flash,gemini-3.6-flash,gemini-flash-latest,
      gemini-3.5-flash-lite,gemini-flash-lite-latest`. The repo variable `GEMINI_MODELS` in saispress-studio
      overrides it (`studio.yml`); `gh` is not installed on the PC, so it was not checked: if it is set, empty it
      or give it the same list.
    - `article.gemini_error`: errors of every model in one line, e.g. "gemini-2.5-flash: HTTP 404; gemini-3.5-flash:
      HTTP 429 (quota dyal l key sala)". Used by `gemini_json` (Events, Info, Site verify) and the voice article.
    - Info keeps stories from 8 (7 for Fès), prompt `PICK` says the same, and pushes only 9 and 10
      (`MIN_SCORE`, `PUSH_SCORE` in `info.py`). Fewer stories also mean fewer Gemini calls on the shared key.
- **Site**: free article, plus the Facebook post after publishing.
  - Voice article (2026-12-06): `studio/article.py`. `POST /api/article/audio` (job: ffmpeg to mono mp3, Gemini with
    the audio inline writes title/body/category/unclear/image_query, then free photo search), `POST /api/article/photos`
    (q), `GET /api/article/thumb/{id}` (thumbs through Studio: Openverse refuses browsers), `photo_id` in
    `/api/site/draft` (downloads the photo, adds «الصورة: credit»). Only photos listed by Studio can be downloaded.
  - Verify before publishing (2026-12-06, user's request, Site tab only): `POST /api/site/verify` (job) runs
    `article.rewrite` (REWRITE_PROMPT = the news bot's article rules) and `article.check_photo` (Gemini vision + EXIF;
    when in doubt "copyright"). The user's photo is saved in the verify job (`result.path`), and publishing sends
    `image_job=<verify job>` or `photo_id`. The voice job no longer searches photos. Tested with the real Gemini:
    media names and "اقرأ أيضا" removed, quote kept; an AFP watermark is flagged; a plain street photo passes.
  - Tested with a French TTS voice note and the real Gemini: faithful article. Openverse photos are generic (Flickr
    1024 px); a Pexels key would give better ones. Not tested: recording on a real phone (iPhone records mp4).

## Done in the last sessions
- "Rkn" is now "Catégorie" (Arabic: التصنيف).
- Akhbar → Site shows the photo, and you can send your own (the `photo` field in `/api/news/draft`).
- New Cover tab.
- News bot (`ZIANI-ALI/saispresse-news-bot`): commit a868e15 on main sends cards to the site (`web_card`, variable `SITE_CARDS_URL`). The cards now arrive: 6 seen on 2026-11-30.
- Instagram token: Studio extends it every 6 hours when less than 10 days are left. Its state is in `data/_ig.json`; the token itself is never stored there.

- Akhbar password (2026-12-20, user's request): the old password (`STUDIO_PASSWORD`) still opens everything; a second
  one, `STUDIO_PASSWORD_AKHBAR`, opens only the Akhbar tab. Its value is in `.env` (given by the user in chat, never in
  git: the repo is public) and must be put by the user in the secret `STUDIO_PASSWORD_AKHBAR` of saispress-studio
  (the workflow passes it); without that secret the second password does not work online. Cookie
  "<exp>.akhbar.<sig>" (the signature covers that password: changing it logs out only those sessions); full sessions
  keep the old "<exp>.<sig>", so nobody was logged out. The middleware answers 403 to an akhbar login on anything but
  `/`, `/logout`, `/api/config`, `/api/jobs/`, `/api/info*` and `/api/push/*`. `/api/config` gives `tabs: ["info"]`
  and the page hides the other tabs and the Site / Instagram pills. Tested on the PC (port 8797): both logins,
  403 on news, site, upscale and data, the page shows only Akhbar.
- Team codes (2026-12-06): the user asked for 3 codes, each opening some tabs (1 = Site, 2 = all, 3 = Events + Site).
  It was built and tested locally, then the user asked to drop it and keep one code that opens every tab. That code
  is the existing secret `STUDIO_PASSWORD`, so the change was reverted and nothing was pushed. If per-tab codes come
  back: role in the cookie ("<exp>.<role>.<hmac>"), `tabs` in `/api/config`, 403 on the other tabs' APIs.

- Speed (2026-12-22, user's request; pushed as 98bad3c). Same features, same results:
  - `studio/net.py`: every HTTP call goes through it (certificates read once: 0.4 s less per call) and state files are
    written with `write_atomic` (no half-written JSON).
  - Bot cards: `site_cards(max_age)` shares one copy of the list (880 KB) for 15 s (list) or 60 s (one card).
  - `/`, `/api/news` and `/api/info` have an ETag (304 with no body when nothing changed), and answers are gzipped.
  - List photos use `/api/news/img/...?thumb=1` (240x300, kept as `data/_cards/<id>/th_*.jpg`).
  - Info: feeds and article pages are read in parallel (23.5 s -> 2.8 s for the feeds); Gemini calls stay one by one
    because of the quota. A scan by hand has its own queue (`SCAN_POOL`).
  - Upscale: bytes in place of floats, less RAM, identical pixels. Push: 8 phones at a time.
  - The page sends no timed requests in the background, and refreshes when it comes back after 2 minutes.

- Insta stopped for the team (2026-12-22, user's request, until he works on it): the tab shows an error card and
  `/api/news/instagram` answers 503 (also for pages already open). To open it again: variable `STUDIO_IG_PAUSED` = `0`
  in saispress-studio (or in `.env` on the PC), then a new run. The Instagram token is still extended meanwhile.

- Hooks (2026-12-22, user's request; his analysis of 69 reels: skip rate under 30% = over 10k views, his reels are at
  about 55%). Each new Info sheet has 3 hooks (`hooks`: type natija / ra9m / so2al, `say` 12 words max, `screen` 3-6
  words, `shot`, `next`), `best`, `best_why`, or `weak` (why the story has no hook, then no hooks at all). Part 1 of
  the script = `say` + `next` of the best one; `hook` = its `say`. In the page «Khdem b hada» swaps part 1 and saves.
  `nums` = digits of a hook not found in the articles (may be there in letters): the page asks to check them.
  Older sheets have no `hooks`: «3awed kteb» makes them.
  - Found while testing: with only a title (Google News), Gemini filled the 130 words with invented details. Now `THIN`
    asks for 40-70 words and nothing else when there is less than 500 characters of text.
  - The first version of the prompt was tried on 4 real stories. The last corrections (shots without the presenter,
    `next` that does not give the answer, THIN) were tried on one title-only story (44 words, 3 parts, 2 shots of 3 without
    the presenter, says that details are missing); then the daily quota was used up. Still to try on stories with full text.
  - Gemini free quota: 20 requests a day for each flash model, 500 for each lite model, shared by all who use the key.

- Fixes (2026-12-22, "solve all the problems"):
  - Akhbar: a script typed and not saved is kept (`inDrafts`, localStorage of the device) through refreshes, tab changes and
    reloads, with a note until «Sjjel»; if the saved script changed meanwhile the page says so. A failed save no longer says
    "saved". «3awed kteb» asks first when the script was changed by hand. The script box shows the whole text.
  - Sheets without `hooks` (older prompt) show a warning. Those made from a title only and not edited are written again by
    the scan (`_old_thin`), because their details may be invented.
  - Site / Insta list: search (Arabic letter variants count as the same) and filters (all, not published yet, urgent, 9/10+).
  - Phone: buttons at least 44 px, publish button always on screen, page header hidden while a card is open.
  - Labels: one language per label, and Site and Insta have their own list title.

- Scripts follow the analysis of the presenter reels (2026-12-23, user's request; report
  `C:\Users\Lenovo\Desktop\Marketing\Analyse-videos-moqadimin-2026-12-23.html`: 17 presenter reels, 610 reels, 6 competitors).
  Pushed to main on 2026-12-23. What changed in `info.py`:
  - `WRITE`: 90-105 words in 5 parts (35-40 s) in place of 130-150 (people watch about 10 s whatever the length; our presenters
    say 2.6 words a second); no longer «bla tswira»; new field `angle` (the strongest human fact, found before the hooks, not kept);
    a hook never opens on the procedure, the date, the court or the source; `screen` 2-4 words; `shot` = the picture under the
    presenter from second 0; the question hook is chosen last (questions brought comments, not views). «تهلاو!» is kept.
  - `scenes` (new field): what the screen shows for parts 2 to 5, shown under the script («Chnou yban f l ecran»).
  - In code: `_part1` makes part 1 equal to the chosen hook; `_cold` replaces a best hook that opens on the procedure.
  - Score (user's request, same day) = the chance that the video goes viral, not the importance of the story. Gemini gives points
    (`VIRAL` in `info.py`, used by `PICK` and again by `WRITE` with the whole text), the code adds them (`_viral`, `POINTS`):
    image 3, people 3, shock 2, share 1, fresh 1 (from the date); `dry` (procedure, ordinary match) = 5 at most. Weights from 600
    reels. The page shows the points, one reason, and 8+ «Forsa kbira», 6-7 «Momkin», under 6 «D3ifa». An estimate: to be compared
    with real views (80 reels, waiting for the Gemini quota); `MIN_SCORE` may need to go down if too few stories are kept.
  - The story must be new (user's rule, same day): Gemini gives `viral.day`, the date of the last thing that really happened (not of the
    article); before yesterday = not kept (`_past`), and a sheet found old with the whole text gets 3 at most (`OLD_MAX`). No date in
    the text: the date of the oldest source counts. A new development (`match` with a later `day`) makes the story new again. In the
    page, stories that are no longer new go to a closed group «Fat 3lihom l we9t» and are not written by themselves.
  - Pictures: Akhbar does not search or generate any. `shot` and `scenes` are only a description of what to film or find.
  - Page: word count and seconds under the script, red over 110 words.
  - Tested with fake answers and in the page, then in part with the real Gemini (2026-12-23).

- Akhbar follows the comparison of strong and weak reels (2026-12-23 evening, user's request; 150 strong and 80 weak reels of 8 pages,
  `C:\Users\Lenovo\Desktop\Marketing\Base-videos`). Pushed to main on 2026-12-23. What changed in `info.py` and `index.html`:
  - Hooks: `natija`, `ra9m`, `so2al` are replaced by `waqe3` («شنو واقع» + the event), `khatar` (danger or harm first), and one that
    fits: `tahdir`, `naf3` (money, daily life), `tswira`, `tanaqod`; 2 hooks are enough when no third fits. Old sheets keep their labels.
  - No controversy (user's rule: he finds it weak, although it does well at Hespress): `JADAL` removes such hooks, and stories that are only
    a controversy or an exchange of statements are not chosen.
  - `_cold` also refuses a hook that opens with «واش», «ردوا بالكم», «شنو واقع؟» with no event, or with a court or procedure after it.
  - `FILLER`: a second sentence that only promises («التفاصيل كتصدم») is removed. `ACCUSE`: a hook saying somebody did it when the
    articles mention no verdict gets a warning in the page (`care`) and is not chosen if another one is fine.
  - Direct (user, same evening): 5 to 9 words, who + what + where, no age or adjective; an unjudged case keeps the person first and adds
    «مشتبه فيه» (a version that began with the victim was refused as not direct). Over `SAY_MAX` (10 words) another hook is chosen if there is one.
  - Score: `viral.open` = how the video can begin. `walou` (nothing strong) = 6 at most, so not kept. `naf3` and `tahdir` that concern
    everybody count shock in full: before, a pension increase got 6 and was lost. Foreign and culture stories get 1 at most for people.
  - Tried with the real Gemini on the news of the day, in a test folder: 2 selections (120 and 60 articles) and 5 stories written twice.
    Only the lite models answered (the others gave 429). Hooks followed the rules; the scripts still have odd Darija and sometimes add a
    word («مسكين», «تخنق»): the presenter must reread. The news bot (`vendor/news_bot`: Site, Insta) was not changed.

- Two facts at the start of a script (2026-12-24, user's request; pushed to main on 2026-12-25). Read from Instagram: the
  two reels that went far (poisoned restaurant, school break-in) gave 4 and 2 facts in the first 6 seconds, and people stayed 21 and 19 s. The
  others gave one fact, then «شنو واقع؟» or the source, and people left at 9 to 12 s. What changed in `info.py` and `index.html`:
  - `next` (second sentence of a hook) is a second fact: who was hurt, how many, the danger that grew, what happened next. It used to ask for
    a question left open: that is where «وعلاش...؟» and «شنو واقع؟» came from. No second fact in the articles: it stays empty.
  - `NOFACT`: a second sentence that is a question or opens on the source is removed. `one` = the hook has no second fact; the page then shows
    a warning (`in.hone`, three languages). The label of the second sentence is now «Ma3louma 2».
  - Part 2 of the script opens on the place, the time or how it happened; the source comes once, in 4 words, at the end of the sentence.
    Part 5 no longer promises "the answer to the question".
  - `_cold`: «شنو واقع فالمحكمة...؟» is now refused like a court after the question.
  - Tried with the real Gemini (lite models, test folder) on 5 stories of the day, old rules against new: second sentence with a fact in 3
    hooks of 15 before, in all 39 of the three tries after. Facts checked against the articles: one detail was wrong («البوليس» for the
    gendarmerie). Part 2 still opens on the court or the union in about half of the scripts, and 2 scripts of 14 came in one paragraph
    without «المقطع 1:» (the old rules did both too). Page checked on a throwaway copy, 420 px wide, in the three languages.

- The source is never named in a script (2026-12-25, user's rule). `WRITE` asks for «حسب بعض المصادر», once, at the end of a sentence;
  `NAMED` / `_unnamed` in `info.py` replace «حسب <paper, site, union, ministry>» when Gemini writes it anyway, in the hooks and the script.
  «حسب الرواية ديالو» and «حسب المعطيات» stay. An institution may still appear when it is the one acting in the story. The page still lists
  the real sources. Scripts written before the change are not rewritten. Tried on 5 real stories with the lite models: no source named.

- Numbers (2026-12-25, user's request: a script said «خمسة دراهم» for 500 dirhams, another gave 29 and 45 for 49.5). `WRITE` asks for digits, copied
  as they are. `_numbers` reads digits and Arabic / Darija number words; `known` (new field) = the numbers of the articles, `nums` (new field) = the
  numbers of the script and of the screen texts that are not among them. The page lists them in red under the script (`in.snums`), and checks
  again when the script is saved. Sheets written before have no `known`: not checked. Not seen by this check: a right number given to the wrong
  thing, a number that is wrong in the article itself, and 1 or 2.

- Any town, and one story from Fès a day (2026-12-25, user's decision: «l'aqwa mn ay mdina, o wa7ed Fès kol nhar»). Before, 56 of the 226
  stories of 72 h were from Fès-Meknès and only 19 named another town.
  - Sources: 16 local papers with their own feed (Sefrou, Marrakech, Tetouan, Larache, Nador, Agadir, Beni Mellal, Azilal...) and one Google
    News search per region on what happens to people there (`REGIONS`, `_EVENTS`). Names that are also common words or towns of other countries
    are written with «ب» or left out, alone they bring foreign news. No feed or refused from the PC: Goud, Alyaoum24, Tanja24, Tanjanews,
    Achamalpress, Ariffino, inews.ma, 24saa, Anfaspress, SNRTnews, Casa24. Which ones refuse GitHub's machines is not known yet: `scan.fails`
    in `/api/info` lists the sources that did not answer at the last scan.
  - `PICK`: the name of the town adds or removes no points; for Fès-Meknès also the medium stories, with the same points. `BATCH` 30: with 60
    Gemini forgot about one story in four. New field `city` ("" = the whole country), corrected by `WRITE` from the article. `_scope`: a town
    of the region is always `fes`.
  - `WRITE`: name the province or the near town when it happened in a village; outside Fès-Meknès a map or the thing itself, no invented view
    of the town (the lite models still write some: the red note in the sheet says what is needed).
  - A sheet written from a headline alone (`thin`) is written again by itself when a paper that can be read brings the story (`_due`).
  - `_parts`: numbers the parts when Gemini forgets «المقطع 1:» (3 scripts of 11).
  - Page: the badge is the town, new filter «Mdoun khrin», and above «Jdad» the choice of the day (`inTop`): the best of Fès-Meknès and the two
    strongest of any town, new events before trials, reports and promises (by the words of the title). Stories kept before the change have no `city` and show «Lmghrib» as before.
  - Tried on the PC on the articles of one day: 686 articles, 23 calls, 91 s, 38 stories (23 from other towns, 26 with a page that can be read).
    Page checked on a separate copy, phone width and desktop, three languages. Not measured: the calls of a whole day online (expected 110 to
    200 of about 560), and whether videos about other towns do as well as those about Fès. To compare on 25 January 2027.

- Gemini daily quota (2026-12-22, the user saw raw "HTTP 429" errors on his phone; all 5 models were out until 08:00 UTC):
  - `article.GeminiQuota`: raised when a refusal is about the daily quota (`quotaId` has "PerDay"), with the time it is
    back. A model without quota is not asked again for 30 minutes. The page shows one clear line with the time, and the
    Gemini pill turns red (`scan.quota` in `/api/info`).
  - Less automatic use (constants at the top of `info.py`): new articles go to Gemini by 30 or every 20 minutes
    (`PICK_MIN`, `PICK_WAIT`; «Qelleb daba» does not wait), at most 250 automatic sheets a day (`WRITE_DAY`), new details
    rewrite a sheet by themselves only for «F l7al9a» or score 9+, every 2 h at most (`REWRITE_*`); the others show a note
    and the button. Automatic work uses the lite models first, so the 20 daily calls of the better models stay for what a
    person asks (site articles, photo check, «3awed kteb»).
  - Tested with fake answers and with one real refusal. The real number of calls per day is not measured: check that the
    quota lasts a whole day after this is online.

## Not tested yet
- A real Akhbar (Info) notification on a phone.
- The presenter using the Info tab for a real show.
- Publishing a real article from Akhbar → Site with your own photo.
- A real Instagram publish from Studio, and a real token refresh.

## Hosting on saispress.com (built 2026-12-03)
User chose: the whole Python Studio runs on GitHub Actions (no rewrite in Next.js). Details in README ("24/7 on GitHub Actions").
- Studio side (this folder): `studio/worker.py`, `.github/workflows/studio.yml`, `/sso` and `/healthz` in `app.py`
  (`STUDIO_SITE_LOGIN` turns on site login; key = sha256("studio-sso|" + BOT_PUBLISH_SECRET)), message `net.moved` in index.html.
  Tested on the PC: SSO (good, replayed, bad, expired tokens), worker 90 s with a real quick tunnel and a fake site.
- Site side: repo `ZIANI-ALI/saispresse`, local clone `C:\Users\Lenovo\Downloads\saispresse\saispresse-repo`,
  branch `studio-admin` (not committed): `src/lib/studio.ts`, `src/app/api/studio/route.ts`,
  `src/app/admin/(dashboard)/studio/page.tsx` (ADMIN and EDITOR), menu entry «الاستوديو», `.studio/` in .gitignore.
  `tsc --noEmit` passes. A token made by the site code is accepted by Studio (checked).
- LIVE since 2026-12-05: this folder is the public repo `ZIANI-ALI/saispress-studio` (branch main). The site branch
  `studio-admin` is merged into main (e6fa53c) and deployed as v71 (hPanel > Deployments: the site is deployed by
  uploading a zip, made with `git archive --format=zip <commit>`). Secrets BOT_PUBLISH_SECRET, GEMINI_API_KEY,
  IG_ACCESS_TOKEN and variable STUDIO_ENABLED=true are set. Checked in Chrome: /admin/studio opens Studio with no
  password, Gemini, Site and Instagram OK, 150 news cards load.
- 2026-12-05, user's choice: the team opens **https://saispress.com/studio** (public fixed link, site commit
  4da7c98, deployed as v72) and types the Studio password (secret `STUDIO_PASSWORD` in saispress-studio, set by the
  user). No site login needed. /admin/studio still works for site admins with no password. (Until 2026-12-06 the
  link changed at each run, so the password was asked again; see the fixed link below.)
- After changing a secret, cancel the running run (it keeps the old values) or wait for the next one.
- Watch: the Instagram state says `problem: new_token` (refresh gives a different token). On Actions, Studio cannot
  save a new token in the secret, so in about 50 days the Instagram pill may turn red: then put a fresh token in the
  `IG_ACCESS_TOKEN` secret of saispress-studio.
- Phone layout (2026-12-05): the page no longer slides sideways: fields are 16px on phones (iPhone zoomed in on
  smaller ones) and `overflow-x: clip` on html/body. Checked at 375px on every tab, not yet on a real phone.
- 2026-12-06, fixed link and installable app (user's request): **https://studio.saispress.com**.
  - DNS of saispress.com moved to Cloudflare (free account, zone saispress.com, nameservers
    `delilah.ns.cloudflare.com` and `mark.ns.cloudflare.com`, set in hPanel). Records before the move are in
    `dns-before-cloudflare.txt` (not in git). All site and mail records are **DNS only** (grey cloud), so traffic still
    goes straight to Hostinger. `@` and `staging` are CNAMEs to `saispress.com.cdn.hstgr.net` and
    `staging.saispress.com.cdn.hstgr.net` (Hostinger CDN IPs change, fixed A records would break). MX, SPF, DKIM
    (hostingermail-a/b/c, brevo1/2) and DMARC are unchanged.
  - From now on DNS is edited in Cloudflare, not in hPanel. Never press "use Hostinger nameservers" in hPanel: it
    would cut studio.saispress.com.
  - Named tunnel `saispress-studio` (Cloudflare > Networking > Tunnels), route `studio.saispress.com` ->
    `http://127.0.0.1:8765`. Secret `CLOUDFLARE_TUNNEL_TOKEN` (set by the user) and variable `STUDIO_PUBLIC_URL` in
    saispress-studio. `worker.py` runs `cloudflared tunnel run` with the token in env `TUNNEL_TOKEN`.
  - Session key online = sha256("studio-session|" + BOT_PUBLISH_SECRET + "|" + STUDIO_PASSWORD): login lasts 14 days
    across runs.
  - PWA: `sw.js` served at `/sw.js` (network only, offline page on failed page loads or 502-504), `/offline`, PNG
    icons (192, 512, maskable, apple-touch), manifest. Checked in Chrome: SW registers, offline page shows when the
    server stops and the app comes back by itself.
  - Site: `STUDIO_URL_RE` accepts `https://studio.saispress.com` (commit 5a14145, merged 0adc551, deployed as v79).
    saispress.com/studio redirects to studio.saispress.com/login. Checked live 2026-12-06.
  - First open on a phone failed with ERR_NAME_NOT_RESOLVED: the Wi-Fi DNS had cached "no such name" from before
    the record existed (about 30 min). Fix: mobile data, wait, or DNS 1.1.1.1. After that the user opened it on the
    phone (2026-12-06).
- Not tested yet: install as an app on a real phone, a real upscale or reel on the runner, and the handover between
  two runs.
- Add features only when the user asks. The app must stay simple.

## Rules
- Never print secrets in chat. `.env` never goes to GitHub.
- Do not change the bot's GitHub secret `IG_ACCESS_TOKEN`.
- No push or deploy without the user's explicit OK.
- Patch scripts: write them as files in the scratchpad. A bash heredoc breaks on apostrophes.
- Import `studio.app` before `studio.covermaker`, because `bin/` must be on PATH for raqm and fribidi.
- To test, start a second server: `PORT=8797 STUDIO_PASSWORD= .venv/Scripts/python.exe -m studio.app`. The user's app runs on port 8765.

- **Everybody is innocent until proven guilty** (user's rule, 25/12/2026). WRITE asks for «متهم» / «مشتبه فيه» in every sentence that says who did it,
  forbids naming a private person and questions that make viewers name a culprit, and ends such scripts with «وكل متهم بريء حتى تثبت إدانتو.». A judgement that can
  still change is said as such. `_accused` lists the sentences that break this (new field `accused`; `court` = "", "first" or "final", read in the articles);
  the page shows them in red under the script (`in.accused`, `in.first`) and checks again after «Sjjel». Older scripts have no list until they are saved or written again.
