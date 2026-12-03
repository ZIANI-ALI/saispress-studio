"""Put SaisPress Studio online from this PC with a Cloudflare Tunnel.

The app still listens on 127.0.0.1 only; cloudflared opens an HTTPS link to it.
- No Cloudflare account: a free random link (https://xxxx.trycloudflare.com), new at each start.
- Fixed link (studio.saispress.com): set CLOUDFLARE_TUNNEL_TOKEN in .env (see README).

Run: start-online.bat  (or  .venv\\Scripts\\python -m studio.online)
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from studio.app import CFG, PASSWORD, PORT  # noqa: E402  (reads .env)


def find_cloudflared() -> str | None:
    for p in (shutil.which("cloudflared"), r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
              r"C:\Program Files\cloudflared\cloudflared.exe", str(ROOT / "bin" / "cloudflared.exe")):
        if p and Path(p).exists():
            return p
    return None


def main() -> None:
    if len(PASSWORD) < 8:
        sys.exit("\n  Zid STUDIO_PASSWORD f .env (8 7rouf wla kter) 9bel ma tkhrj en ligne.\n")
    cf = find_cloudflared()
    if not cf:
        sys.exit("\n  cloudflared ma kaynch. Installih: winget install --id Cloudflare.cloudflared\n")

    env = {**os.environ, "STUDIO_ONLINE": "1"}
    app = subprocess.Popen([sys.executable, "-m", "studio.app"], cwd=ROOT, env=env)
    time.sleep(3)

    token = CFG.get("CLOUDFLARE_TUNNEL_TOKEN", "")
    fixed = CFG.get("STUDIO_PUBLIC_URL", "")
    cmd = [cf, "tunnel", "--no-autoupdate"]
    cmd += ["run", "--token", token] if token else ["--url", f"http://127.0.0.1:{PORT}"]
    tun = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")

    def announce(url: str) -> None:
        (ROOT / "ONLINE-URL.txt").write_text(url + "\n", encoding="utf-8")
        line = "=" * (len(url) + 8)
        print(f"\n  {line}\n  SaisPress Studio en ligne:\n\n      {url}\n\n"
              "  B3t had l lien l l'équipe (m3a mot de passe). Khlli had l fenetre m7loula.\n"
              f"  {line}\n", flush=True)
        webbrowser.open(url)

    if token and fixed:
        threading.Timer(4, announce, [fixed]).start()

    shown = False
    try:
        for out in tun.stdout:  # cloudflared logs; the random link shows up here
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", out)
            if m and not shown:
                shown = True
                announce(m.group(0))
            elif "ERR" in out and not shown:
                print("  cloudflared:", out.strip()[-200:], flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        tun.terminate()
        app.terminate()


if __name__ == "__main__":
    main()
