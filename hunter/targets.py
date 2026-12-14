"""On-demand: open roles at big tech / frontier AI labs and top European scale-ups (Series A+).

Runs only when asked (GitHub workflow "Target companies", triggered by a push to
requests/targets.txt or by hand). Uses the same identify / gates / score as the daily run,
plus a few extra title families that big companies use for Nessim's lane
(startup programs, ecosystem, community, developer relations, market launch).

    python -m hunter.targets            # writes TARGETS.md and data/targets.json
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from . import match
from .model import norm_company
from .sources import ats, workday

ROOT = Path(__file__).resolve().parents[1]
EXTRA_TITLES = re.compile(
    r"startups? (program|marketing|partnerships|ecosystem|success|community)|founders? (program|success|ecosystem)|"
    r"ecosystem|community (manager|lead|marketing)|developer relations|devrel|"
    r"programs? (manager|lead)|accelerator|venture (partnerships|programs)|market (launch|entry|expansion)|"
    r"country (lead|manager)|regional marketing|emea marketing", re.I)


def main() -> None:
    profile = match.load_profile()
    with open(ROOT / "config" / "targets.toml", "rb") as f:
        cfg = tomllib.load(f)
    companies = cfg.get("company", [])
    names = {(c["ats"], c["board"].lower()): c for c in companies}

    boards = {"ashby": [], "greenhouse": [], "lever": []}
    for c in companies:
        if c["ats"] in boards:
            boards[c["ats"]].append(c["board"])
    raw: list[dict] = []
    with tempfile.TemporaryDirectory() as tmp:
        bf = Path(tmp) / "boards.json"
        bf.write_text(json.dumps(boards))
        out = Path(tmp) / "t"
        subprocess.run([sys.executable, str(ats.ENGINE), "--all", "--since", f"{profile['search']['window_days']}d",
                        "--no-db", "--sort", "recent", "--out", str(out), "--concurrency", "6",
                        "--boards-from", str(bf)], check=True)
        for r in json.loads(out.with_suffix(".json").read_text(encoding="utf-8")):
            j = ats.to_job(r)
            c = names.get((r["ats"], r.get("company", "").lower()))
            if c:
                j["company"], j["tier"] = c["name"], c["tier"]
            raw.append(j)
    for c in companies:
        if c["ats"] == "workday":
            try:
                for j in workday.fetch_company(c["name"], c["board"], profile["workday"]["queries"]):
                    j["tier"] = c["tier"]
                    raw.append(j)
            except Exception as e:
                print(f"  workday {c['name']}: {e}")
    print(f"collected {len(raw)} open roles at {len(companies)} target companies")

    lane = []
    for j in raw:
        t = match.identify(j, profile)
        if not t and EXTRA_TITLES.search(j["title"]) and not profile["_re"]["exclude"].search(j["title"]):
            t = 2
        if t:
            j["lane_tier"] = t
            lane.append(j)

    def _enrich(j):
        return workday.enrich(j) if j.get("workday_api") else ats.enrich(j)
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(_enrich, lane))

    proposed = set(json.loads((ROOT / "data" / "proposed_companies.json").read_text()).get("companies", []))
    import hashlib
    res = []
    for j in lane:
        j.update(match.score(j, profile, j["lane_tier"]))
        j["company_proposed_before"] = hashlib.sha1(norm_company(j["company"]).encode()).hexdigest()[:16] in proposed
        res.append(j)
    res.sort(key=lambda j: (-j["rank"], -j["location_priority"]))
    keep = [j for j in res if j["score"] >= profile["search"]["candidate_score"]]

    now = datetime.now(timezone.utc)
    slim = [{k: v for k, v in j.items() if k not in ("description", "key")} | {"description_excerpt": (j.get("description") or "")[:600]}
            for j in keep]
    (ROOT / "data" / "targets.json").write_text(json.dumps(slim, indent=1, ensure_ascii=False), encoding="utf-8")

    lines = [f"# Target companies · {now.date().isoformat()}", "",
             f"{len(companies)} companies scanned ({sum(1 for c in companies if c['tier']=='big-tech')} big tech / AI labs, "
             f"{sum(1 for c in companies if c['tier']=='eu-scaleup')} European scale-ups) · {len(raw)} open roles · "
             f"{len(lane)} in lane · {len(keep)} at 6.5+", ""]
    for tier, label in (("big-tech", "Big tech and AI labs"), ("eu-scaleup", "Top European startups (Series A+)")):
        rows = [j for j in keep if j.get("tier") == tier][:25]
        lines += [f"## {label}", ""]
        if not rows:
            lines += ["_Nothing at 6.5+ right now._", ""]
            continue
        lines += ["| Score | Company | Role | Where | Type | Posted | Flags | Link |", "|---|---|---|---|---|---|---|---|"]
        for j in rows:
            fl = (["company proposed before"] if j["company_proposed_before"] else []) + j["gates_flagged"]
            lines.append(f"| {j['score']} | {j['company']} | {j['title']} | {j['where']} | {j['job_type']} | "
                         f"{(j.get('posted_at') or '?')[:10]} | {'; '.join(fl)[:120].replace('|', '/') or '—'} | [open]({j['url']}) |")
        lines.append("")
    lines += ["## Check by hand (no public job board feed)", ""]
    lines += [f"- {m['name']} ({m['tier']}): {m['careers']}" for m in cfg.get("manual", [])]
    lines += ["", "_Pre-scores from text. Claude reads each role in full before proposing it._", ""]
    (ROOT / "TARGETS.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(keep)} roles at 6.5+ written to TARGETS.md")


if __name__ == "__main__":
    main()
