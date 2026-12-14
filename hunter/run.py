"""Daily run: collect -> identify -> dedupe -> enrich -> gate + score -> shortlist.

    python -m hunter.run                       # everything
    python -m hunter.run --skip ats,workday    # quick run on feeds + Job Seek only
    python -m hunter.run --ats-refresh recent  # also rediscover recently added ATS boards
    python -m hunter.run --include-seen        # do not hide roles shown in earlier runs

Outputs (in data/ and the repo root):
    SHORTLIST.md              the roles worth Nessim's time, best first
    data/shortlist.json       same, with rubric, gates, sources
    data/candidates.json      6.0-7.4: for Claude to read in full before deciding
    data/sources_status.json  how many jobs each source returned, and errors
    data/seen.json            every role ever shortlisted (never shown twice)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import match
from .model import norm_company
from .sources import ats, feeds, jseek, workday

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


# ------------------------------------------------------------------ collect
def collect(profile: dict, skip: set[str], ats_refresh: str | None, ats_limit: int | None) -> tuple[list[dict], dict]:
    jobs: list[dict] = []
    status: dict[str, dict] = {}

    def record(name: str, fn):
        t0 = time.time()
        try:
            got = fn()
            status[name] = {"ok": True, "jobs": len(got), "seconds": round(time.time() - t0, 1)}
            return got
        except Exception as e:
            status[name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300],
                            "seconds": round(time.time() - t0, 1)}
            print(f"[{name}] FAILED: {e}")
            return []

    tasks = {name: fn for name, fn in feeds.READERS.items() if name not in skip}

    if "jseek" not in skip:
        js = profile["jseek"]
        tasks["jseek"] = lambda: jseek.run(js["queries"], js["locations"])

    if "workday" not in skip:
        with open(ROOT / "config" / "workday.toml", "rb") as f:
            companies = tomllib.load(f).get("company", [])
        q = profile["workday"]["queries"]

        def wd():
            out, limited = [], 0
            for c in companies:
                try:
                    out += workday.fetch_company(c["name"], c["url"], q)
                except Exception as e:
                    print(f"  workday {c['name']}: {e}")
                    limited += "429" in str(e)
                    if limited >= 3:
                        print("  workday: rate-limited 3 times, stopping for today")
                        break
            return out
        tasks["workday"] = wd

    if "ats" not in skip:
        def run_ats():
            rows = ats.run_engine(profile["search"]["window_days"], refresh=ats_refresh, limit=ats_limit)
            return [ats.to_job(r) for r in rows]
        tasks["ats (ashby/greenhouse/lever)"] = run_ats

    with ThreadPoolExecutor(max_workers=len(tasks) or 1) as ex:
        futures = {name: ex.submit(record, name, fn) for name, fn in tasks.items()}
        for name, fut in futures.items():
            jobs += fut.result()
    return jobs, status


# ------------------------------------------------------------------ dedupe
SOURCE_RANK = {"ATS/ashby": 0, "ATS/greenhouse": 0, "ATS/lever": 0, "Workday": 1, "Job Seek": 2}


def dedupe(jobs: list[dict]) -> list[dict]:
    """Same company + same title = one role. Keep the company's own ATS link first."""
    best: dict[str, dict] = {}
    for j in jobs:
        k = j["key"]
        if k not in best:
            best[k] = j
            continue
        cur = best[k]
        srcs = sorted(set(cur["sources"]) | set(j["sources"]))
        if SOURCE_RANK.get(j["source"], 5) < SOURCE_RANK.get(cur["source"], 5):
            j["sources"] = srcs
            if not j.get("description") and cur.get("description"):
                j["description"] = cur["description"]
            best[k] = j
        else:
            cur["sources"] = srcs
            for f in ("description", "posted_at", "salary", "location", "employment_type"):
                if not cur.get(f) and j.get(f):
                    cur[f] = j[f]
    return list(best.values())


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip", default="", help="comma-separated sources to skip")
    ap.add_argument("--ats-refresh", choices=["full", "recent"], default=None)
    ap.add_argument("--ats-limit", type=int, default=None, help="max boards per ATS (testing)")
    ap.add_argument("--include-seen", action="store_true")
    args = ap.parse_args()

    profile = match.load_profile()
    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    now = datetime.now(timezone.utc)

    raw, status = collect(profile, skip, args.ats_refresh, args.ats_limit)
    print(f"collected {len(raw)} jobs")

    # identify on the title first: cheap, and it keeps enrichment to a few hundred calls
    lane = []
    for j in raw:
        tier = match.identify(j, profile)
        if tier:
            j["tier"] = tier
            lane.append(j)
    roles = dedupe(lane)
    print(f"{len(lane)} in lane by title, {len(roles)} after dedupe")

    need = [j for j in roles if not j.get("description")]
    def _enrich(j):
        if j.get("ats"):
            return ats.enrich(j)
        if j.get("workday_api"):
            return workday.enrich(j)
        return j
    with ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(_enrich, need))

    proposed = set(_load(DATA / "proposed_companies.json", {}).get("companies", []))
    seen = _load(DATA / "seen.json", {})

    scored = []
    for j in roles:
        r = match.score(j, profile, j["tier"])
        j.update(r)
        ch = hashlib.sha1(norm_company(j["company"]).encode()).hexdigest()[:16]
        j["company_proposed_before"] = ch in proposed
        j["seen_before"] = j["key"] in seen
        j.pop("description_full", None)
        scored.append(j)

    def sort_key(j):
        return (-j["rank"], -j["location_priority"], j.get("posted_at") or "")
    scored.sort(key=sort_key)

    min_s, cand_s = profile["search"]["min_score"], profile["search"]["candidate_score"]
    fresh = [j for j in scored if args.include_seen or not j["seen_before"]]
    # one role per company per day, so one big employer can't fill the list
    picked, companies = [], set()
    for j in fresh:
        c = norm_company(j["company"])
        if j["score"] >= cand_s and c not in companies:
            picked.append(j); companies.add(c)
    top = [j for j in picked if j["score"] >= min_s]
    fill = [j for j in picked if j["score"] < min_s]
    short = top[: profile["search"]["shortlist_size"]]
    if len(short) < profile["search"]["shortlist_min"]:
        short += fill[: profile["search"]["shortlist_min"] - len(short)]
    cands = [j for j in picked if j not in short][:80]

    for j in short:
        seen[j["key"]] = {"first_shown": now.date().isoformat(), "company": j["company"], "title": j["title"]}

    def slim(j):
        d = {k: v for k, v in j.items() if k not in ("description", "key")}
        d["description_excerpt"] = (j.get("description") or "")[:600]
        return d

    _save(DATA / "shortlist.json", [slim(j) for j in short])
    _save(DATA / "candidates.json", [slim(j) for j in cands])
    _save(DATA / "seen.json", seen)
    status["_run"] = {"at": now.isoformat(), "collected": len(raw), "in_lane": len(lane),
                      "unique_roles": len(roles), "failed_gates": sum(1 for j in scored if j["gates_failed"]),
                      "shortlist": len(short), "candidates": len(cands)}
    _save(DATA / "sources_status.json", status)
    write_markdown(short, cands, status, now)
    print(json.dumps(status["_run"], indent=1))


def write_markdown(short, cands, status, now) -> None:
    ok = [f"{k} ({v['jobs']})" for k, v in status.items() if not k.startswith("_") and v.get("ok")]
    bad = [f"{k} ({v['error'][:80]})" for k, v in status.items() if not k.startswith("_") and not v.get("ok")]
    lines = [f"# Shortlist · {now.date().isoformat()}", "",
             f"**Sources searched:** {', '.join(ok) or 'none'}"]
    if bad:
        lines.append(f"**Sources that failed:** {', '.join(bad)}")
    run = status["_run"]
    lines += ["", f"{run['collected']} jobs collected → {run['unique_roles']} in Nessim's lane → "
              f"{run['shortlist']} at 7.5+ (new only) · {run['candidates']} candidates at 6–7.4", ""]
    if not short:
        lines.append("_No new role at 7.5+ today._")
    else:
        lines += ["| Score | Company | Role | Where | Type | Posted | Flags | Link |",
                  "|---|---|---|---|---|---|---|---|"]
        for j in short:
            fl = (["company proposed before"] if j["company_proposed_before"] else []) + j["gates_flagged"]
            flags = "; ".join(fl)[:140].replace("|", "/") or "—"
            lines.append(f"| {j['score']} | {j['company']} | {j['title']} | {j['where']} | "
                         f"{j['job_type']}{' (contract OK)' if j['contract_friendly'] and j['job_type'] != 'contract/freelance' else ''} | {(j.get('posted_at') or '?')[:10]} | "
                         f"{flags} | [open]({j['url']}) |")
        lines += ["", "Rubric lines:", ""]
        lines += [f"- **{j['company']} · {j['title']}**: {j['rubric']} (sources: {', '.join(j['sources'])})"
                  for j in short]
    lines += ["", "_Pre-scores from text. The job-hunter skill reads each role in full and confirms "
              "the score before anything is proposed._", ""]
    (ROOT / "SHORTLIST.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
