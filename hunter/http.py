"""Tiny stdlib HTTP helpers with retries. No dependencies."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

CONTACT = os.environ.get("JOB_SCRAPER_CONTACT", "")
UA = "job-hunter/1.0 (+https://github.com/nessim8/job-hunter)" + (f" {CONTACT}" if CONTACT else "")


def _request(url: str, data: bytes | None = None, headers: dict | None = None,
             timeout: int = 25, retries: int = 2) -> bytes:
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    hdrs.update(headers or {})
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs,
                                         method="POST" if data is not None else "GET")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            if e.code in (400, 401, 403, 404, 410):
                raise
            if e.code == 429:
                if attempt >= 1:   # rate-limited twice: give up fast, the caller moves on
                    raise
                wait = e.headers.get("Retry-After", "")
                time.sleep(min(20, int(wait)) if wait.isdigit() else 8)
                continue
            time.sleep(2 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise last  # type: ignore[misc]


def get_text(url: str, **kw) -> str:
    return _request(url, **kw).decode("utf-8", "replace")


def get_json(url: str, **kw):
    return json.loads(_request(url, headers={"Accept": "application/json"}, **kw))


def post_json(url: str, payload: dict, **kw):
    body = json.dumps(payload).encode()
    raw = _request(url, data=body, headers={"Content-Type": "application/json",
                                             "Accept": "application/json"}, **kw)
    return json.loads(raw)
