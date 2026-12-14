"""Company job boards on Ashby, Greenhouse and Lever (mherzog4/job-boards, vendored).

The vendored engine pulls every listed posting from ~13,000 boards. We run it with
--all --since <window>, keep rows whose title passes our title filter, then fetch the
full description only for those (a few hundred calls, not 13,000).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import http
from ..model import make_job

ENGINE = Path(__file__).resolve().parents[2] / "vendor" / "job_boards" / "job_boards.py"


def run_engine(since_days: int, refresh: str | None = None, limit: int | None = None) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "ats"
        cmd = [sys.executable, str(ENGINE), "--all", "--since", f"{since_days}d", "--no-db",
               "--sort", "recent", "--out", str(out), "--concurrency", "16"]
        if refresh == "full":
            cmd.append("--refresh-boards")
        elif refresh == "recent":
            cmd.append("--refresh-recent")
        if limit:
            cmd += ["--limit", str(limit)]
        try:
            # Discovery talks to the Wayback Machine, which can hang for an hour: cap it.
            subprocess.run(cmd, check=True, timeout=20 * 60 if refresh else None)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if not refresh:
                raise
            # Board discovery depends on the Wayback Machine / Common Crawl, which can be down.
            # Fall back to the bundled seed (~4,000 boards) rather than losing the whole source.
            print("board discovery failed; scanning the bundled seed boards instead")
            cmd = [c for c in cmd if c not in ("--refresh-boards", "--refresh-recent")]
            subprocess.run(cmd, check=True)
        return json.loads((out.with_suffix(".json")).read_text(encoding="utf-8"))


def to_job(row: dict) -> dict:
    return make_job(
        source=f"ATS/{row['ats']}", title=row.get("title", ""),
        company=row.get("company", ""), url=row.get("jobUrl", ""),
        location=row.get("location", ""), remote=bool(row.get("isRemote")) or None,
        posted_at=row.get("publishedAt", ""), employment_type=row.get("employmentType", ""),
        extra={"ats": row["ats"], "ats_slug": row.get("company", ""), "ats_id": row.get("id", ""),
               "workplace": row.get("workplaceType", "")})


_ashby_cache: dict[str, dict] = {}


def enrich(job: dict) -> dict:
    """Fill the description (and a better company name when the board gives one)."""
    ats, slug, jid = job.get("ats"), job.get("ats_slug"), job.get("ats_id")
    try:
        if ats == "ashby":
            if slug not in _ashby_cache:
                data = http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
                                     "?includeCompensation=true")
                _ashby_cache[slug] = {str(j.get("id")): j for j in data.get("jobs", [])}
            j = _ashby_cache[slug].get(str(jid), {})
            job["description"] = (j.get("descriptionPlain") or "")[:20000]
            comp = (j.get("compensation") or {}).get("compensationTierSummary")
            if comp:
                job["salary"] = comp
        elif ats == "greenhouse":
            j = http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}")
            from ..model import plain
            job["description"] = plain(j.get("content", ""))[:20000]
            if j.get("company_name"):
                job["company"] = j["company_name"]
        elif ats == "lever":
            j = http.get_json(f"https://api.lever.co/v0/postings/{slug}/{jid}")
            parts = [j.get("descriptionPlain") or ""]
            for lst in j.get("lists") or []:
                parts.append(f"{lst.get('text', '')}: {lst.get('content', '')}")
            parts.append(j.get("additionalPlain") or "")
            from ..model import plain
            job["description"] = plain(" ".join(parts))[:20000]
    except Exception as e:  # keep the job, mark that we could not read the body
        job["enrich_error"] = str(e)[:200]
    return job
