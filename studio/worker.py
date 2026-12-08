"""Run SaisPress Studio on GitHub Actions (see .github/workflows/studio.yml).

One run lasts RUN_MINUTES (about 5 h 40), then the workflow starts the next one, like the news bot:
1. Puts back the saved state (published articles, Instagram token dates) from STATE_DIR.
2. Starts the app on 127.0.0.1 and a Cloudflare tunnel: the named tunnel of CLOUDFLARE_TUNNEL_TOKEN
   (fixed link STUDIO_PUBLIC_URL, e.g. https://studio.saispress.com), else a quick tunnel (random link).
3. Sends the link to the site every minute (POST STUDIO_REGISTER_URL, Bearer BOT_PUBLISH_SECRET).
   saispress.com/admin/studio reads it, checks the admin login and opens Studio with a short token (/sso).
4. At the end: waits for running jobs (10 min at most), tells the site a new run is starting, saves the state.

Run: python -m studio.worker   (env: BOT_PUBLISH_SECRET, STUDIO_SITE_LOGIN, GEMINI_API_KEY, IG_ACCESS_TOKEN...)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PORT = int(os.environ.get("PORT", "8765"))
LOCAL = f"http://127.0.0.1:{PORT}"
SECRET = os.environ.get("BOT_PUBLISH_SECRET", "").strip()
REGISTER = os.environ.get("STUDIO_REGISTER_URL", "https://saispress.com/api/studio")
RUN_MINUTES = float(os.environ.get("RUN_MINUTES") or 340)
STATE_DIR = Path(os.environ.get("STATE_DIR") or ROOT / "state")
# What survives from one run to the next. Job folders (photos, videos) do not.
STATE_ITEMS = ("_published.json", "_ig.json", "_events.json", "_push.json", "_info.json")
# Named tunnel (Cloudflare account, saispress.com on Cloudflare DNS): fixed link, installable app.
TUNNEL_TOKEN = os.environ.get("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
PUBLIC_URL = os.environ.get("STUDIO_PUBLIC_URL", "").strip().rstrip("/")

stop = threading.Event()


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def restore_state() -> None:
    DATA.mkdir(exist_ok=True)
    for name in STATE_ITEMS:
        src = STATE_DIR / name
        if src.is_dir():
            shutil.copytree(src, DATA / name, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, DATA / name)
    log("state:", [n for n in STATE_ITEMS if (DATA / n).exists()])


def save_state() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    for name in STATE_ITEMS:
        src = DATA / name
        if src.is_dir():  # replaced, so removed files (deleted events) do not come back
            shutil.rmtree(STATE_DIR / name, ignore_errors=True)
            shutil.copytree(src, STATE_DIR / name)
        elif src.is_file():
            shutil.copy2(src, STATE_DIR / name)
    log("state saved")


def register(url: str, status: str) -> None:
    try:
        r = httpx.post(REGISTER, json={"url": url, "status": status, "until": int(END)},
                       headers={"Authorization": f"Bearer {SECRET}"}, timeout=20)
        if r.status_code != 200:
            log("register:", r.status_code, r.text[:200])
    except httpx.HTTPError as e:
        log("register:", e)


def health(base: str, timeout: float = 10) -> dict | None:
    try:
        r = httpx.get(base + "/healthz", timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def start_tunnel() -> tuple[subprocess.Popen, str]:
    """Returns the cloudflared process and the https link once it answers."""
    cf = shutil.which("cloudflared") or str(ROOT / "bin" / "cloudflared")
    if TUNNEL_TOKEN and PUBLIC_URL:
        # the token goes by env (TUNNEL_TOKEN), not on the command line
        tun = subprocess.Popen([cf, "tunnel", "--no-autoupdate", "run"], env={**os.environ, "TUNNEL_TOKEN": TUNNEL_TOKEN},
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        threading.Thread(target=lambda: [None for _ in tun.stdout], daemon=True).start()
        return tun, wait_answer(tun, PUBLIC_URL)
    tun = subprocess.Popen([cf, "tunnel", "--no-autoupdate", "--url", LOCAL],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    url = ""
    t0 = time.time()
    for line in tun.stdout:
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if m:
            url = m.group(0)
            break
        if time.time() - t0 > 90:
            break
    if not url:
        tun.kill()
        raise RuntimeError("cloudflared did not give a link")
    # keep reading its logs, or the pipe fills up and cloudflared blocks
    threading.Thread(target=lambda: [None for _ in tun.stdout], daemon=True).start()
    return tun, wait_answer(tun, url)


def wait_answer(tun: subprocess.Popen, url: str) -> str:
    for _ in range(60):  # the link takes a few seconds to answer
        if health(url):
            log("tunnel:", url)
            return url
        time.sleep(3)
    tun.kill()
    raise RuntimeError("tunnel link does not answer: " + url)


START = time.time()
END = START + RUN_MINUTES * 60


def main() -> None:
    if len(SECRET) < 32 or not os.environ.get("STUDIO_SITE_LOGIN"):
        sys.exit("BOT_PUBLISH_SECRET (32+) and STUDIO_SITE_LOGIN are needed")
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    restore_state()
    cookies = os.environ.get("YTDLP_COOKIES", "")
    if cookies.strip():
        f = ROOT / "cookies.txt"
        f.write_text(cookies, encoding="utf-8")
        os.environ["YTDLP_COOKIES_FILE"] = str(f)

    env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(PORT), "STUDIO_ONLINE": "1", "PYTHONUNBUFFERED": "1"}
    app = subprocess.Popen([sys.executable, "-m", "studio.app"], cwd=ROOT, env=env)
    for _ in range(120):
        if health(LOCAL, 3) or app.poll() is not None:
            break
        time.sleep(1)
    if not health(LOCAL, 3):
        sys.exit("the app did not start")

    tun, url = start_tunnel()
    last_save = time.time()
    try:
        while not stop.is_set() and time.time() < END:
            if app.poll() is not None:
                log("app stopped, code", app.returncode)
                break
            if tun.poll() is not None or not health(url, 20):
                log("tunnel lost, new one")
                tun.kill()
                tun, url = start_tunnel()
            register(url, "on")
            if time.time() - last_save > 1800:  # copy now, the cache is saved by the workflow at the end
                save_state()
                last_save = time.time()
            stop.wait(60)

        # end of the run: let running jobs finish (10 min at most), new jobs are still accepted meanwhile
        t0 = time.time()
        while not stop.is_set() and time.time() - t0 < 600:
            h = health(LOCAL, 5)
            if not h or not h.get("busy"):
                break
            register(url, "on")
            stop.wait(20)
    finally:
        register("", "restart")
        tun.terminate()
        app.terminate()
        try:
            app.wait(15)
        except subprocess.TimeoutExpired:
            app.kill()
        save_state()


if __name__ == "__main__":
    main()
