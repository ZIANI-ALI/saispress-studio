"""HTTP calls of Studio, plus small helpers for state files.

httpx.get / httpx.post read the certificate list again at each call (about 0.4 s of CPU). Here it is read once and
shared. Each call still has its own connection and cookies, so nothing leaks from one site to another.
"""
from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

import httpx

_lock = threading.Lock()
_ctx = None


def _ssl():
    global _ctx
    with _lock:
        if _ctx is None:
            _ctx = httpx.create_ssl_context()
    return _ctx


def request(method: str, url: str, **kw) -> httpx.Response:
    return httpx.request(method, url, verify=_ssl(), **kw)


def get(url: str, **kw) -> httpx.Response:
    return request("GET", url, **kw)


def post(url: str, **kw) -> httpx.Response:
    return request("POST", url, **kw)


def write_atomic(dst: Path, data: bytes | str) -> None:
    """Written next to dst, then renamed: a reader never sees half a file, and a crash keeps the old one."""
    tmp = dst.with_name(f"{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
