# SaisPress Studio

Page for the team: publish the news bot's cards on saispress.com and Instagram, write articles, and prepare the
presenter's news show.
Works on PC and phone, in Darija, Arabic or French (buttons at the top right).

## Start on this PC only
1. Double-click `start.bat`. The first time it installs everything (needs Python 3.12+ and ffmpeg).
2. The page opens at http://127.0.0.1:8765 (use 127.0.0.1, not localhost: Windows may try IPv6 first).
3. Fill in `.env` (Gemini key, BOT_PUBLISH_SECRET), then restart `start.bat`.

## Put it online (team, phones)
1. `.env` must have `STUDIO_PASSWORD` (8 characters or more). Give it only to the team.
2. Double-click `start-online.bat`. It starts the app and a Cloudflare Tunnel, then prints the link
   (`https://....trycloudflare.com`) and saves it in `ONLINE-URL.txt`.
3. Send the link and the password to the team. Keep the window open: closing it, or turning off the PC, stops the link.

The free link changes at each start. For a fixed link such as `studio.saispress.com`:
- the domain's DNS must be on Cloudflare (free account);
- Cloudflare dashboard > Zero Trust > Networks > Tunnels > Create tunnel, public hostname `studio.saispress.com` -> `http://127.0.0.1:8765`;
- put the tunnel token in `.env` as `CLOUDFLARE_TUNNEL_TOKEN=...` and `STUDIO_PUBLIC_URL=https://studio.saispress.com`.

On phones: open the link, then "Add to Home screen" to get it as an app.

### 24/7 on GitHub Actions, at https://studio.saispress.com
No PC needed. The team opens **https://studio.saispress.com** (or https://saispress.com/studio, which sends there) and
types the Studio password (GitHub secret `STUDIO_PASSWORD`). Site admins and editors can also use
https://saispress.com/admin/studio (menu «الاستوديو»), with no password.
- `.github/workflows/studio.yml` runs `studio/worker.py`: the app + the Cloudflare named tunnel `saispress-studio`
  (secret `CLOUDFLARE_TUNNEL_TOKEN`, variable `STUDIO_PUBLIC_URL`). Without them it falls back to a quick tunnel with
  a random `trycloudflare.com` link. Each run lasts about 5 h 30, then starts the next one (like the news bot).
- Between two runs Studio is off for about 2 minutes. The app then shows «الاستوديو كيتعاود يشعل» (service worker
  `studio/static/sw.js`, page `offline.html`) and comes back by itself. The login lasts 14 days across runs: online,
  the session key is made from `BOT_PUBLISH_SECRET` and `STUDIO_PASSWORD`.
- Install on phones: Android Chrome menu > «Installer l'application»; iPhone Safari > Partager > «Sur l'écran d'accueil».
- Do not run `start-online.bat` with the same tunnel token while the Actions run is on: both would answer the same link.
- Every minute the worker sends its link to `https://saispress.com/api/studio` (Bearer `BOT_PUBLISH_SECRET`). The site
  page signs a 2-minute, one-use token with a key made from the same secret; Studio checks it at `/sso`.
- Kept between runs (Actions cache): `_published.json`, `_ig.json`, `_push.json`, `_info.json`. Job files (photos, videos) are not.
- Setup, once, in the GitHub repo of Studio (must be public for free minutes; secrets stay private):
  - Secrets: `STUDIO_PASSWORD` (8+ characters), `BOT_PUBLISH_SECRET` (same as hPanel), `GEMINI_API_KEY`, `CLOUDFLARE_TUNNEL_TOKEN`, `IG_ACCESS_TOKEN` (optional).
  - Variables: `STUDIO_ENABLED` = `true`, `STUDIO_PUBLIC_URL` = `https://studio.saispress.com`, `IG_USER_ID` (optional), `GEMINI_MODELS` (optional).
  - Actions > Studio > Run workflow, once. To stop: `STUDIO_ENABLED` = `false`.

### On a server instead of this PC
`Dockerfile` runs the app on a VPS (2 GB RAM or more). Set the `.env` values as environment variables on the server.
`STUDIO_PASSWORD` is required there, the app refuses to start without it.

## Parts
Three tabs: **Site** and **Insta** (the news bot's cards, from saispress.com) and **Akhbar** (the presenter's news).
- **Site / Insta**: the same cards in both tabs, each with its own part:
  - **Insta**: cover + caption. Publishes the post (with `IG_ACCESS_TOKEN` and `IG_USER_ID` in `.env`), or, without them,
    gives the files to post by hand. Then gives the story 9:16 of the same cover (bot design) and the link for the sticker.
  - **Site**: shows the photo that goes on the site (or "Tswira khra" to send your own), publishes the article,
    then gives the Facebook post for the groups (text + short link, and the photo).
  What was published is kept in `data/_published.json`.
  The Instagram token lasts 60 days: Studio extends it by itself (checked every 6 hours while it runs, extended when
  less than 10 days are left), like the news bot. If it cannot, the Instagram pill at the top turns red: generate a new
  token on developers.facebook.com and replace `IG_ACCESS_TOKEN` in `.env`. Not running for 60 days = token expired.
- **Akhbar** (code name `info`): the news our presenter tells on camera (daily news show in Darija on Instagram).
  - Every 10 minutes Studio reads the RSS of Moroccan news sites (Hespress, Hespress FR, MAP, Madar21, Barlamane,
    Hibapress, Kifache, Febrayer, Assabah, Lakome, FesNews) and Google News (Morocco top news + Fès-Meknès), list
    `SOURCES` in `studio/info.py`. Gemini groups the articles by story, keeps the ones that work for the show with a
    score out of 10 (8 and more, 7 for Fès-Meknès) and adds new outlets to a story already kept.
  - For each story Studio reads the article pages and Gemini writes the presenter's sheet: 3 hooks to choose from, Darija facecam
    script (35-40 s, 5 parts «المقطع 1...», ends with «تهلاو!»), what the screen shows for each part, key facts, why it matters, what is not confirmed, the official source, titles in Arabic, French and
    English, and the sources. "Copy caption" gives the caption: the three titles and the sources.
  - "Zid khbar": a link (the page is read) or a pasted text, the sheet is written at once.
  - Each story: "F l7al9a" (for the next show), "Tsowwer", "Ma n7tajouch", edit the script, rewrite, delete.
    Stories are removed after 72 hours, except those marked "F l7al9a".
  - «Qelleb daba» (and the scan) also adds new articles to stories already kept. Their sheet is written again by itself
    («Tafasil jdad») for stories «F l7al9a» or 9/10 and more, except a script changed by hand; for the others the page
    says that new details came: «3awed kteb» adds them.
  - Gemini is free but limited per day: new articles are grouped (30, or every 20 minutes) and 250 sheets a day are written
    automatically. When the quota is used up the page says at what time it is back.
  - Stories with 9/10 and 10/10 go to the phones that turned on notifications in this tab.
- **Upscale ×2**: no tab of its own. A button next to each photo you send (Site part of a card, and the free article) makes it twice
  bigger with Real-ESRGAN on CPU (same model as the news bot), then uses the bigger photo. Only for photos under 2 MP.
- **Maqal jdid** (button in the Site tab): publishes title, text, category and photo through `/api/bot/publish` (SEO auto), after a confirm. Tick "Brouillon" to send a draft instead.
  **Golha b sswt**: record the topic (or send an audio file, 10 min max). Gemini listens and writes the article in Arabic
  (title, text, category), and lists what was not clear. Without a photo of yours, Studio shows free photos
  (Openverse, plus Pexels / Pixabay if the secrets `PEXELS_API_KEY` / `PIXABAY_API_KEY` are set), picks the first one,
  and adds its credit («الصورة: ...») at the end of the article. Always reread before publishing.
  **Verifier 9bel ma tnchr** (required: the "Nchr f site" button only shows after it): Gemini rewrites the article with the
  news bot's rules (same facts, new wording, no media names, quotes kept) and looks at the photo. A photo judged under
  copyright (watermark, media logo, TV screenshot, agency-like photo, EXIF copyright), or no photo, gives a list of free
  photos to pick from; "Tswira dyali" lets the author keep their own photo after a confirm. Changing the photo resets the check.
  After publishing, Gemini writes the Facebook post for the groups.

## Notes
- Login: one shared password (`STUDIO_PASSWORD`), session of 14 days. Changing it logs everyone out.
  A second password, `STUDIO_PASSWORD_AKHBAR` (optional, `.env` and the GitHub secret of the same name), opens only
  the Akhbar tab: for the presenter.
  8 wrong passwords in 15 minutes block that address for 15 minutes.
- `vendor/news_bot` is a copy of the news bot (cover design, Upscale model). Update it when the bot changes.
- `bin/fribidi-0.dll` lets Pillow join Arabic letters on Windows.
- `data/` holds the job files (photos, videos). Safe to empty.
- Translations are in `studio/static/index.html` (object `T`) and `studio/static/login.html`.
