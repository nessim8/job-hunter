"""Workday career sites (ported to Python from meetshukla/JobSearch-MCP, MIT).

Workday has no global search: each company has a tenant and a site, e.g.
https://salesforce.wd12.myworkdayjobs.com/External_Career_Site . Big tenants list
thousands of jobs, 20 per page, so we search each one by our role keywords.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .. import http
from ..model import make_job

_REMOTE = re.compile(r"\bremote\b|work from home|\bwfh\b|anywhere|distributed", re.I)


def posted_on(text: str | None) -> str:
    """'Posted Today', 'Posted Yesterday', 'Posted 3 Days Ago', 'Posted 30+ Days Ago'."""
    t = (text or "").lower()
    now = datetime.now(timezone.utc)
    if not t:
        return ""
    if re.search(r"today|just posted|hours? ago", t):
        return now.isoformat()
    if "yesterday" in t:
        return (now - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\s*(\+)?\s*days?\s+ago", t)
    if m:
        return (now - timedelta(days=int(m.group(1)) + (1 if m.group(2) else 0))).isoformat()
    return ""


def parts(url: str) -> tuple[str, str, str]:
    u = urlparse(url)
    tenant = u.hostname.split(".")[0]
    segs = [s for s in u.path.split("/") if s and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", s)]
    return u.hostname, tenant, segs[0]


def fetch_company(name: str, url: str, queries: list[str], pages: int = 2) -> list[dict]:
    host, tenant, site = parts(url)
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    seen: dict[str, dict] = {}
    for q in queries[:6]:
        for offset in range(0, pages * 20, 20):
            time.sleep(1.5)  # Workday rate-limits fast clients
            data = http.post_json(api, {"appliedFacets": {}, "limit": 20, "offset": offset,
                                        "searchText": q})
            posts = data.get("jobPostings") or []
            for p in posts:
                path = p.get("externalPath")
                if not path:
                    continue
                jid = path.split("_")[-1]
                loc = p.get("locationsText") or ""
                seen[jid] = make_job(
                    source="Workday", title=p.get("title", ""), company=name,
                    url=f"https://{host}/{site}{path}", apply_url=f"https://{host}/{site}{path}/apply",
                    location=loc, remote=bool(_REMOTE.search(loc)) or bool(re.search("remote", p.get("remoteType") or "", re.I)),
                    posted_at=posted_on(p.get("postedOn")),
                    extra={"workday_path": path, "workday_api": f"https://{host}/wday/cxs/{tenant}/{site}"})
            if len(posts) < 20:
                break
    return list(seen.values())


def enrich(job: dict) -> dict:
    try:
        d = http.get_json(job["workday_api"] + job["workday_path"])
        info = d.get("jobPostingInfo") or {}
        from ..model import plain
        job["description"] = plain(info.get("jobDescription", ""))[:20000]
        if info.get("timeType"):
            job["employment_type"] = info["timeType"]
    except Exception as e:
        job["enrich_error"] = str(e)[:200]
    return job
