"""Web Push to the phones and PCs that turned on notifications (Info tab).

The VAPID key is made from BOT_PUBLISH_SECRET, so it stays the same from one GitHub Actions run to the next
(no new secret needed). Subscriptions: data/_push.json, kept between runs (studio/worker.py STATE_ITEMS).
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .net import write_atomic


class Push:
    def __init__(self, data: Path, secret: str, public_url: str = ""):
        self.file = data / "_push.json"
        self.lock = threading.RLock()
        self.vapid = _vapid(secret, public_url.strip())

    @property
    def key(self) -> str:
        """Public key for the browser, or "" when push is off."""
        return self.vapid[1] if self.vapid else ""

    def subs(self) -> list[dict]:
        with self.lock:
            try:
                return json.loads(self.file.read_text(encoding="utf-8"))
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
            write_atomic(self.file, json.dumps(subs[-200:]))

    def unsubscribe(self, endpoint: str) -> None:
        with self.lock:
            write_atomic(self.file, json.dumps([s for s in self.subs() if s["endpoint"] != endpoint]))

    def notify(self, title: str, body: str, skip: str = "", only: str = "", url: str = "/?tab=info") -> int:
        """Sends a push to every subscription (or only one). Returns how many got it. Dead ones are removed."""
        if not self.vapid:
            return 0
        from pywebpush import WebPushException, webpush
        payload = json.dumps({"title": title[:120], "body": body[:300], "url": url}, ensure_ascii=False)
        to = [s for s in self.subs() if s["endpoint"] != skip and (not only or s["endpoint"] == only)]
        if not to:
            return 0
        dead = []

        def send(s: dict) -> bool:
            try:
                webpush(s, payload, vapid_private_key=self.vapid[0], vapid_claims={"sub": self.vapid[2]}, ttl=12 * 3600, timeout=20)
                return True
            except WebPushException as e:
                code = getattr(e.response, "status_code", 0)
                if code in (404, 410):
                    dead.append(s["endpoint"])
                else:
                    print("push:", code, str(e)[:200], flush=True)
            except Exception as e:
                print("push:", e.__class__.__name__, flush=True)
            return False
        with ThreadPoolExecutor(min(8, len(to))) as ex:  # one slow phone does not hold the others
            sent = sum(ex.map(send, to))
        for ep in dead:
            self.unsubscribe(ep)
        return sent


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
