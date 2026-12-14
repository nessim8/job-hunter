"""One shape for every job, whatever the source."""
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def plain(text: str | None) -> str:
    if not text:
        return ""
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", html.unescape(str(text))))).strip()


def iso_date(value) -> str:
    """Best-effort ISO-8601 (UTC) from epoch seconds/ms, RFC-822 or ISO strings."""
    if value in (None, "", 0):
        return ""
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
            v = float(value)
            if v > 1e12:
                v /= 1000
            return datetime.fromtimestamp(v, tz=timezone.utc).isoformat()
        s = str(value).strip()
        try:
            return parsedate_to_datetime(s).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass
        s = s.replace("Z", "+00:00")
        if len(s) == 10:
            s += "T00:00:00+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def norm_company(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("inc", "").replace("ltd", ""))


def norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (title or "").lower())


def make_job(*, source: str, title: str, company: str, url: str, location: str = "",
             remote: bool | None = None, posted_at="", description: str = "",
             employment_type: str = "", salary: str = "", apply_url: str = "",
             extra: dict | None = None) -> dict:
    title = plain(title)
    company = plain(company)
    key = hashlib.sha1(f"{norm_company(company)}|{norm_title(title)}".encode()).hexdigest()[:16]
    return {
        "key": key,
        "source": source,
        "sources": [source],
        "title": title,
        "company": company,
        "location": plain(location),
        "remote": remote,
        "posted_at": iso_date(posted_at),
        "employment_type": plain(employment_type),
        "salary": plain(salary),
        "url": url,
        "apply_url": apply_url or url,
        "description": plain(description)[:20000],
        **(extra or {}),
    }
