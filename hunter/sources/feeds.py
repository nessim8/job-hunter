"""Remote job boards: public APIs and RSS feeds.

Each reader returns a list of jobs in the shape of hunter.model.make_job.
Board terms: link back to the original posting (we always keep the board's URL),
call each API at most a few times a day, and credit the source (the `source` field).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .. import http
from ..model import make_job

MARKETING_HINT = re.compile(
    r"market|growth|partner|brand|content|community|demand|acquisition|go-to-market|gtm|"
    r"launch|lifecycle|affiliate|ecosystem|expansion", re.I)


# ---------------------------------------------------------------- RSS helpers
def _xml(text: str) -> ET.Element:
    text = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
    return ET.fromstring(text.encode("utf-8"))


def _child(item: ET.Element, *names: str) -> str:
    for el in item.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag in names and (el.text or "").strip():
            return el.text.strip()
    return ""


def parse_rss(text: str, source: str, split_company: bool = False) -> list[dict]:
    root = _xml(text)
    out = []
    for item in root.iter():
        if item.tag.split("}")[-1].lower() not in ("item", "entry"):
            continue
        title = _child(item, "title")
        link = _child(item, "link", "guid")
        if not link:
            for el in item:
                if el.tag.split("}")[-1] == "link" and el.get("href"):
                    link = el.get("href")
        company = _child(item, "company", "companyname", "company_name", "author", "creator")
        if split_company and ":" in title and not company:
            company, title = [s.strip() for s in title.split(":", 1)]
        location = _child(item, "region", "location", "locationrestrictions", "country")
        out.append(make_job(
            source=source, title=title, company=company, url=link, location=location,
            remote=True, posted_at=_child(item, "pubdate", "published", "updated", "date"),
            description=_child(item, "description", "summary", "content", "encoded"),
            employment_type=_child(item, "type", "jobtype", "employmenttype"),
        ))
    return out


# ---------------------------------------------------------------- readers
def remoteok() -> list[dict]:
    data = http.get_json("https://remoteok.com/api")
    out = []
    for j in data:
        if not isinstance(j, dict) or "position" not in j:
            continue  # first element is RemoteOK's legal notice
        sal = ""
        if j.get("salary_min"):
            sal = f"${j.get('salary_min')}-{j.get('salary_max') or ''}"
        out.append(make_job(
            source="RemoteOK", title=j.get("position", ""), company=j.get("company", ""),
            url=j.get("url", ""), apply_url=j.get("apply_url", ""), location=j.get("location", ""),
            remote=True, posted_at=j.get("epoch") or j.get("date"),
            description=j.get("description", ""), salary=sal,
            extra={"tags": j.get("tags") or []}))
    return out


def remotive() -> list[dict]:
    out = []
    for q in ("category=marketing", "category=sales-business", "search=growth"):
        data = http.get_json(f"https://remotive.com/api/remote-jobs?{q}")
        for j in data.get("jobs", []):
            out.append(make_job(
                source="Remotive", title=j.get("title", ""), company=j.get("company_name", ""),
                url=j.get("url", ""), location=j.get("candidate_required_location", ""),
                remote=True, posted_at=j.get("publication_date"), description=j.get("description", ""),
                employment_type=j.get("job_type", ""), salary=j.get("salary", ""),
                extra={"tags": j.get("tags") or []}))
    return out


def himalayas() -> list[dict]:
    return parse_rss(http.get_text("https://himalayas.app/jobs/rss"), "Himalayas")


def jobscollider() -> list[dict]:
    return parse_rss(http.get_text("https://jobscollider.com/remote-jobs.rss"), "JobsCollider")


def weworkremotely() -> list[dict]:
    out: list[dict] = []
    errors: list[str] = []
    for cat in ("remote-marketing-jobs", "remote-sales-and-marketing-jobs"):
        try:
            out += parse_rss(http.get_text(f"https://weworkremotely.com/categories/{cat}.rss"),
                             "We Work Remotely", split_company=True)
        except Exception as e:
            errors.append(f"{cat}: {e}")
    if not out and errors:
        raise RuntimeError("; ".join(errors))
    return out


def arbeitnow(pages: int = 5) -> list[dict]:
    out = []
    url = "https://www.arbeitnow.com/api/job-board-api"
    for _ in range(pages):
        data = http.get_json(url)
        for j in data.get("data", []):
            out.append(make_job(
                source="Arbeitnow", title=j.get("title", ""), company=j.get("company_name", ""),
                url=j.get("url", ""), location=j.get("location", ""), remote=bool(j.get("remote")),
                posted_at=j.get("created_at"), description=j.get("description", ""),
                employment_type=", ".join(j.get("job_types") or []),
                extra={"tags": j.get("tags") or []}))
        url = (data.get("links") or {}).get("next")
        if not url:
            break
    return out


def jobicy() -> list[dict]:
    out = []
    for q in ("count=100&industry=marketing", "count=100&geo=europe", "count=100&geo=emea",
              "count=100&tag=growth"):
        try:
            data = http.get_json(f"https://jobicy.com/api/v2/remote-jobs?{q}")
        except Exception:
            continue
        for j in data.get("jobs", []):
            sal = ""
            if j.get("annualSalaryMin"):
                sal = f"{j.get('salaryCurrency', '')} {j.get('annualSalaryMin')}-{j.get('annualSalaryMax', '')}"
            jt = j.get("jobType")
            out.append(make_job(
                source="Jobicy", title=j.get("jobTitle", ""), company=j.get("companyName", ""),
                url=j.get("url", ""), location=j.get("jobGeo", ""), remote=True,
                posted_at=j.get("pubDate"), description=j.get("jobDescription") or j.get("jobExcerpt", ""),
                employment_type=", ".join(jt) if isinstance(jt, list) else (jt or ""), salary=sal))
    return out


def workingnomads() -> list[dict]:
    out = []
    for j in http.get_json("https://www.workingnomads.com/api/exposed_jobs/"):
        out.append(make_job(
            source="Working Nomads", title=j.get("title", ""), company=j.get("company_name", ""),
            url=j.get("url", ""), location=j.get("location", ""), remote=True,
            posted_at=j.get("pub_date"), description=j.get("description", ""),
            extra={"tags": (j.get("tags") or "").split(",") if isinstance(j.get("tags"), str) else j.get("tags") or []}))
    return out


def hn_whos_hiring() -> list[dict]:
    """Latest 'Ask HN: Who is hiring?' thread, one job per top-level comment."""
    hits = http.get_json("https://hn.algolia.com/api/v1/search_by_date?"
                         "tags=story,author_whoishiring&hitsPerPage=10")["hits"]
    thread = next((h for h in hits if "who is hiring" in (h.get("title") or "").lower()), None)
    if not thread:
        return []
    tree = http.get_json(f"https://hn.algolia.com/api/v1/items/{thread['objectID']}")
    out = []
    for c in tree.get("children") or []:
        text = c.get("text") or ""
        first = re.split(r"<p>|\n", text, 1)[0]
        parts = [p.strip() for p in re.sub(r"<[^>]+>", "", first).split("|")]
        if len(parts) < 2:
            continue
        out.append(make_job(
            source="HN Who's Hiring", title=" | ".join(parts[1:3]), company=parts[0],
            url=f"https://news.ycombinator.com/item?id={c['id']}",
            location=" | ".join(parts[2:]), remote=bool(re.search(r"remote", first, re.I)),
            posted_at=c.get("created_at"), description=text))
    return out


READERS = {
    "remoteok": remoteok,
    "remotive": remotive,
    "himalayas": himalayas,
    "jobscollider": jobscollider,
    "weworkremotely": weworkremotely,
    "arbeitnow": arbeitnow,
    "jobicy": jobicy,
    "workingnomads": workingnomads,
    "hn": hn_whos_hiring,
}
