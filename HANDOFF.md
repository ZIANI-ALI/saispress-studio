# SaisPress Studio: handoff

Last update: 2026-12-03. Read this first in a new conversation, then `README.md`.

## What the app is
Web app for the SaisPress team, in `studio/` (FastAPI), with a page in Darija, Arabic and French.
- Start on the PC: `start.bat` (http://127.0.0.1:8765).
- Online: `start-online.bat` starts the app and a Cloudflare quick tunnel. The link is random at each start and is saved in `ONLINE-URL.txt`. A login with `STUDIO_PASSWORD` from `.env` is required (8+ characters).
- After any code change, close the `start-online.bat` window and start it again.

## Tabs
- **Akhbar**: cards from the news bot, read from `https://saispress.com/api/bot/cards` (kept 3 days on the site). Two parts:
  - Instagram: publishes the cover with the Graph API (`IG_ACCESS_TOKEN`; the user ID is found by itself), then gives the 9:16 story and the sticker link.
  - Site: shows the 16:9 photo that will be published, with a "Tswira khra" button to send another photo. It publishes the article, then gives the Facebook post with the short link.
  - What was published is kept in `data/_published.json`.
- **Viral**: removed on 2026-12-05 at the user's request (not useful). Code is in git history before that date
  (`studio/viral.py`, commit 9763955).
- **Upscale**: Real-ESRGAN x2 or x4.
- **Reel**: link or file, then the montage from `vendor/montage_bot`.
- **Cover** (new): the user's photo under the news bot cover design (`studio/covermaker.py`, which uses `vendor/news_bot/cover.py`).
  - Title size fits by itself.
  - Choices: form A (photo on top) or D (whole photo), category, عاجل, صورة تعبيرية.
  - Drag the photo to frame it. Drag the logo anywhere.
  - Downloads: post 4:5 and story 9:16.
  - API: `/api/cover/photo`, `/api/cover/render` (kind = preview, post or story), `/api/cover/logo`. Photos are kept 2 days in `data/_cover`.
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

## Not tested yet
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
  user). No site login needed. /admin/studio still works for site admins with no password. The login cookie belongs
  to the run's link, so the password is asked again after each new run (~5 h 30).
- After changing a secret, cancel the running run (it keeps the old values) or wait for the next one.
- Watch: the Instagram state says `problem: new_token` (refresh gives a different token). On Actions, Studio cannot
  save a new token in the secret, so in about 50 days the Instagram pill may turn red: then put a fresh token in the
  `IG_ACCESS_TOKEN` secret of saispress-studio.
- Phone layout (2026-12-05): the page no longer slides sideways: fields are 16px on phones (iPhone zoomed in on
  smaller ones) and `overflow-x: clip` on html/body. Checked at 375px on every tab, not yet on a real phone.
- Not tested yet: from a phone, a real upscale or reel on the runner, and the handover between two runs.
- Add features only when the user asks. The app must stay simple.

## Rules
- Never print secrets in chat. `.env` never goes to GitHub.
- Do not change the bot's GitHub secret `IG_ACCESS_TOKEN`.
- No push or deploy without the user's explicit OK.
- Patch scripts: write them as files in the scratchpad. A bash heredoc breaks on apostrophes.
- Import `studio.app` before `studio.covermaker`, because `bin/` must be on PATH for raqm and fribidi.
- To test, start a second server: `PORT=8797 STUDIO_PASSWORD= .venv/Scripts/python.exe -m studio.app`. The user's app runs on port 8765.
