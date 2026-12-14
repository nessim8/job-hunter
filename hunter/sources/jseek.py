"""Job Seek (jseek.co, colophon-group/jobseek): thousands of European company career pages.

Public REST API, no key: GET https://jseek.co/api/v1/search?q=&loc=&wm=&etype=&locale=
It returns companies, each with up to a few top postings (id, title, location, url).
Job data is CC BY-NC 4.0: personal, non-commercial use, credit Job Seek (we keep
its URL and the `source` field).
"""
from __future__ import annotations

import time
from urllib.parse import urlencode

from .. import http
from ..model import make_job

API = "https://jseek.co/api/v1/search"


def search(q: str, loc: str = "", wm: str = "", etype: str = "", locale: str = "en") -> list[dict]:
    params = {k: v for k, v in {"q": q, "loc": loc, "wm": wm, "etype": etype, "locale": locale}.items() if v}
    time.sleep(2.5)  # Job Seek allows 30 requests a minute
    data = http.get_json(f"{API}?{urlencode(params)}")
    out = []
    for c in data.get("companies") or []:
        for p in c.get("topPostings") or []:
            out.append(make_job(
                source="Job Seek", title=p.get("title", ""), company=c.get("name", ""),
                url=p.get("url", ""), location=p.get("location") or loc,
                remote=True if wm == "remote" else None,
                extra={"jseek_query": params}))
    return out


def run(queries: list[str], locations: list[str], remote: bool = True) -> list[dict]:
    jobs: list[dict] = []
    calls = [(q, loc, "") for q in queries for loc in locations]
    if remote:
        calls += [(q, "", "remote") for q in queries]
    limited = 0
    for q, loc, wm in calls:
        try:
            jobs += search(q, loc=loc, wm=wm)
        except Exception as e:
            print(f"  jseek {q!r} {loc or wm}: {e}")
            if "429" in str(e):
                limited += 1
                if limited >= 3:
                    print("  jseek: rate-limited 3 times, stopping for today")
                    break
    return jobs
