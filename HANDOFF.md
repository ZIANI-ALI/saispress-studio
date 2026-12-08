# SaisPress Studio: handoff

Last update: 2026-12-06. Read this first in a new conversation, then `README.md`.

## What the app is
Web app for the SaisPress team, in `studio/` (FastAPI), with a page in Darija, Arabic and French.
- Start on the PC: `start.bat` (http://127.0.0.1:8765).
- Live for the team: https://studio.saispress.com (GitHub Actions, see "Hosting on saispress.com" below).
- Online from the PC: `start-online.bat` starts the app and a Cloudflare quick tunnel. The link is random at each start and is saved in `ONLINE-URL.txt`. A login with `STUDIO_PASSWORD` from `.env` is required (8+ characters).
- After any code change, close the `start-online.bat` window and start it again.

## Tabs
- **Akhbar**: cards from the news bot, read from `https://saispress.com/api/bot/cards` (kept 3 days on the site). Two parts:
  - Instagram: publishes the cover with the Graph API (`IG_ACCESS_TOKEN`; the user ID is found by itself), then gives the 9:16 story and the sticker link.
  - Site: shows the 16:9 photo that will be published, with a "Tswira khra" button to send another photo. It publishes the article, then gives the Facebook post with the short link.
  - What was published is kept in `data/_published.json`.
- **Viral**: removed on 2026-12-05 at the user's request (not useful). Code is in git history before that date
  (`studio/viral.py`, commit 9763955).
- **Upscale**: tab removed on 2026-12-06 (user's request). Now a button «Upscale ×2» next to each photo upload:
  Akhbar > Site (own photo, or the card photo through `/api/news/upscale`), Site (`sImg`) and Cover. The page sends the
  photo to `/api/upscale`, gets the bigger JPEG back and uses it in place of the first one (`upscaleFile` in index.html).
  Photos over 2 MP are refused (`MAX_INPUT_PIXELS`). Tested on the PC in the three places.
- **Reel**: link or file, then the montage from `vendor/montage_bot`.
  - Checked 2026-12-06 against the bot repo `ZIANI-ALI/Saispress_montage_bot`: `montage.py` is the same file
    (1706 lines), the Gemini prompt (`POST_PROMPT` in app.py) is the same text, assets and yt-dlp options match. So the
    video is the same as the bot's. Only the way to choose differs (page instead of Telegram buttons). The vendored
    `bot.py` is ahead of the repo (it sends a cover JPEG); Studio does not use `bot.py`.
  - Page name of the source (2026-12-06, user's choice): no longer filled by itself, it stays empty (= no source)
    unless the user types it. The platform is still chosen by itself.
  - No Instagram publish for reels (the bot has none either): the user downloads reel.mp4 and cover.jpg.
  - Risk on GitHub Actions: Instagram, TikTok and Facebook often refuse downloads from server IPs without cookies.
    The secret `YTDLP_COOKIES` is not set in saispress-studio. If a link fails, upload the file instead, or set
    the secret (content of a cookies.txt). Not tested yet: a real link on the runner.
- **Cover** (new): the user's photo under the news bot cover design (`studio/covermaker.py`, which uses `vendor/news_bot/cover.py`).
  - Title size fits by itself.
  - Choices: form A (photo on top) or D (whole photo), category, عاجل, صورة تعبيرية.
  - Drag the photo to frame it. Drag the logo anywhere.
  - Downloads: post 4:5 and story 9:16.
  - 2026-12-06, user said "the photo does not go up": the API works live (checked from Chrome with a JPG up to
    4032x3024). Two fixes: a tap on the empty preview now opens the file picker on `click` (phones refuse it on
    `pointerdown`), and HEIC/HEIF photos (iPhone, some Samsung) are read with `pillow-heif` (new in requirements; file
    fields accept .heic). Not checked on a real phone yet.
  - API: `/api/cover/photo`, `/api/cover/render` (kind = preview, post or story), `/api/cover/logo`. Photos are kept 2 days in `data/_cover`.
- **Events** (2026-12-06, user's request): events to cover in the region, found in the news or added by hand, with
  phone notifications (user's choice: number on the tab + push). The first version read the mailbox
  journal.sais.akhbar@gmail.com over IMAP; the user then asked to drop the mail and use other sources.
  - `studio/events.py`: `SOURCES` = 4 Google News RSS searches (`when:2d`, cities of the region OR event words, ar + fr)
    + RSS of Hespress régions, FesNews, MAP Express. Every 30 min (and at start), articles of the last 3 days not read
    yet go to Gemini by 40; it returns only upcoming events in the region (PROMPT/SCHEMA; all schema fields must stay
    `required`, else Gemini leaves them out). Read links are kept in `_events.json` "seen" (6000 max).
  - Checked from the PC: the 7 sources answer (about 200 articles), 6 real events kept (e.g. the HR forum at Fès on
    2026-12-17, sit-in at Bouadel/Taounate), 82 s. Some events dated "today" may be reports of the same day.
  - Sites that did not answer from the PC: fes24.ma, mapfes.ma, region-fes-meknes.ma, fes.ma (503). Facebook pages
    cannot be read without an account.
  - API: `GET/POST /api/events`, `POST /api/events/{id}` (edit, status new/cover/done/skip), `DELETE /api/events/{id}`,
    `POST /api/events-check` (job), `/api/push/subscribe|unsubscribe|test`.
  - Push: pywebpush, VAPID key derived from BOT_PUBLISH_SECRET (`_vapid`), the same on every run. `sw.js` shows the
    notification and opens `/?tab=events`. Checked: payload encrypted and decrypted with a local endpoint, VAPID
    claims OK.
  - Live (2026-12-06): commit cf19651 pushed, the old run was cancelled and run #20 started with it. On
    studio.saispress.com the tab shows, the first scan from the runner had no error (sources FesNews, Google News,
    Hespress, MAP) and kept 4 events (Aero Industry Connect at Fès on 2026-12-08, HR forum on 2026-12-17, Bouadel
    sit-in, Loukili nadwa at Meknès). Not tested yet: a real notification on a phone (from the app installed on the
    home screen; on iPhone not from Safari).
- **Info** (2026-12-06, user's request): a news show in Darija by our presenter, like the Instagram pages
  `inidnews` (449k: presenter on camera, 1 or 2 stories per reel, caption = title AR/FR/EN + "المصادر: ...") and
  `hamza.elouali.elalami` (116k: face cam, short hook captions with 🚨, crime/security, Fès, prices). The tab gives the
  presenter each story with its details before he records, and fast (before those pages).
  - `studio/info.py`: `SOURCES` = 11 RSS (checked from the PC; Le360, Alyaoum24, SNRTnews, Medias24, Le Desk, Chouftv
    refuse or have no feed) + 4 Google News feeds. Every 10 min (loop starts 60 s after the app), articles of the last
    24 h not read yet go to Gemini by 60 (`PICK`): it groups them by story, gives `score` 1-10, `scope` fes/maroc/monde,
    `cat`, and `match` = id of a story already kept (then only the sources are added). Kept: score >= 7 (6 for fes).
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
    375 px (no sideways scroll) and on desktop. Not pushed yet. Not tested: on the runner, a real push on a phone.
  - The first prompt gave scripts in fus7a: the WRITE prompt now has Darija words, banned fus7a phrases and an example.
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

- Team codes (2026-12-06): the user asked for 3 codes, each opening some tabs (1 = Site, 2 = all, 3 = Events + Site).
  It was built and tested locally, then the user asked to drop it and keep one code that opens every tab. That code
  is the existing secret `STUDIO_PASSWORD`, so the change was reverted and nothing was pushed. If per-tab codes come
  back: role in the cookie ("<exp>.<role>.<hmac>"), `tabs` in `/api/config`, 403 on the other tabs' APIs.

## Not tested yet
- A real Events notification on a phone.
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
