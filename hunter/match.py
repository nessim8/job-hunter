"""Identify and match: the job-hunter skill's gates and /10 rubric, as code.

identify(job)  -> lane tier from the title (3/2/1) or None (off-lane, or a deal-breaker title)
gate(job)      -> list of (gate, "FAIL"|"FLAG", evidence line)
score(job)     -> rubric breakdown and total /10, plus the location priority used to sort

This is a pre-score from text. The skill still reads every shortlisted job in full
and confirms the score before anything reaches Nessim.
"""
from __future__ import annotations

import re
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROFILE_PATH = Path(__file__).resolve().parents[1] / "config" / "profile.toml"


def load_profile(path: Path = PROFILE_PATH) -> dict:
    with open(path, "rb") as f:
        p = tomllib.load(f)
    t = p["titles"]
    p["_re"] = {
        "top": re.compile("|".join(t["lane_top"]), re.I),
        "mid": re.compile("|".join(t["lane_mid"]), re.I),
        "low": re.compile("|".join(t["lane_low"]), re.I),
        "exclude": re.compile("|".join(t["exclude"]), re.I),
    }
    return p


# ------------------------------------------------------------------ helpers
def _has(text: str, words: list[str]) -> list[str]:
    tl = text.lower()
    return [w for w in words if re.search(r"(?<![a-z])" + re.escape(w.lower()) + r"(?![a-z])", tl)]


def _line(text: str, m: re.Match, width: int = 90) -> str:
    a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
    return "…" + text[a:b].strip() + "…"


_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?|ans)\b"
                    r"(?:\s+(?:of|d'))?(?:\s+\w+){0,4}?\s+(?:experience|expérience)", re.I)

_GERMAN = re.compile(r"\b(und|der|die|das|wir|sie|mit|für|nicht|eine?n?|unsere?|bei|zu)\b", re.I)
_ITALIAN = re.compile(r"\b(e|il|la|di|che|per|con|una?|del|della|nostro|siamo)\b", re.I)
_ENGLISH = re.compile(r"\b(and|the|you|with|for|our|will|are|to|of)\b", re.I)


def years_required(text: str) -> int | None:
    found = [int(m.group(1)) for m in _YEARS.finditer(text) if 0 < int(m.group(1)) < 25]
    return max(found) if found else None


def doc_language(text: str) -> str:
    sample = text[:3000]
    en = len(_ENGLISH.findall(sample))
    de = len(_GERMAN.findall(sample))
    it = len(_ITALIAN.findall(sample))
    if de > en * 1.2 and de > 15:
        return "de"
    if it > en * 1.5 and it > 25:
        return "it"
    return "en_or_fr"


def _days_old(posted_at: str) -> float | None:
    if not posted_at:
        return None
    try:
        dt = datetime.fromisoformat(posted_at)
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - dt).total_seconds() / 86400


# ------------------------------------------------------------------ identify
def identify(job: dict, p: dict) -> int | None:
    title = job.get("title", "")
    r = p["_re"]
    if r["exclude"].search(title) and not re.search(r"fractional", title, re.I):
        return None
    if r["top"].search(title):
        return 3
    if r["mid"].search(title):
        return 2
    if r["low"].search(title):
        return 1
    return None


# ------------------------------------------------------------------ gates
def gate(job: dict, p: dict) -> list[tuple[str, str, str]]:
    g = p["gates"]
    text = f"{job.get('title', '')} . {job.get('location', '')} . {job.get('description', '')}"
    out: list[tuple[str, str, str]] = []

    age = _days_old(job.get("posted_at", ""))
    if age is not None and age > p["search"]["window_days"]:
        out.append(("Fresh", "FAIL", f"posted {int(age)} days ago"))
    elif age is None:
        out.append(("Fresh", "FLAG", "no posted date on the source"))

    yrs = years_required(job.get("description", ""))
    if yrs is not None:
        if yrs > g["max_years"]:
            out.append(("Years", "FAIL", f"asks {yrs}+ years"))
        elif yrs == g["max_years"]:
            out.append(("Years", "FLAG", f"asks {yrs} years"))

    for lang in g["fail_languages"]:
        hard = re.search(
            rf"(fluent|fluency|native|mother tongue|business[- ]level|professional[- ]level|"
            rf"proficien\w*|excellent|strong|c1|c2|written and spoken)[^.\n]{{0,50}}\b{lang}\b|"
            rf"\b{lang}\b[^.\n]{{0,30}}(required|mandatory|essential|must|is a must|"
            rf"native|fluent|c1|c2)", text, re.I)
        if hard:
            soft = re.search(rf"\b{lang}\b[^.\n]{{0,30}}(plus|nice to have|bonus|advantage|preferred)",
                             text, re.I)
            out.append(("Language", "FLAG" if soft else "FAIL", _line(text, hard)))
            break
    lang = doc_language(job.get("description", ""))
    if lang in ("de", "it"):
        out.append(("Language", "FAIL", f"posting written in {'German' if lang == 'de' else 'Italian'}"))

    for phrase in g["fail_lines"]:
        m = re.search(re.escape(phrase), text, re.I)
        if m:
            out.append(("Authorization/Pay", "FAIL", _line(text, m)))
            break
    for phrase in g["flag_regions"]:
        m = re.search(re.escape(phrase), text, re.I)
        if m:
            out.append(("Work rule", "FLAG", _line(text, m)))
            break
    return out


# ------------------------------------------------------------------ where
def location_priority(job: dict, p: dict) -> tuple[int, str]:
    """4 France, 3 Italy, 2 remote Europe/EMEA/Africa/worldwide, 1 relocation target, 0 other."""
    loc = p["locations"]
    where = f"{job.get('location', '')} {'remote' if job.get('remote') else ''}"
    desc = job.get("description", "")[:4000]
    if _has(where, loc["priority_france"]):
        return 4, "France"
    if _has(where, loc["priority_italy"]):
        return 3, "Italy"
    remote_hit = _has(where, loc["remote_ok"]) or (job.get("remote") and
                                                  _has(desc, ["europe", "emea", "worldwide", "anywhere", "cet"]))
    if remote_hit:
        return 2, "Remote (" + ", ".join((_has(where, loc["remote_ok"]) or ["remote"])[:2]) + ")"
    if _has(where, loc["relocation_targets"]):
        return 1, "Relocation target"
    if _has(desc, ["relocation package", "relocation support", "visa sponsorship", "we sponsor"]):
        return 1, "Relocation offered"
    return 0, "Other"


# ------------------------------------------------------------------ score
def score(job: dict, p: dict, tier: int) -> dict:
    desc = job.get("description", "")
    text = f"{job.get('title', '')} {desc}"
    gates = gate(job, p)
    fails = [x for x in gates if x[1] == "FAIL"]
    flags = [x for x in gates if x[1] == "FLAG"]

    proof_hits = _has(text, p["proof"]["keywords"])
    proof = 0 if not desc else min(3, round(len(proof_hits) / 3))
    if not desc:  # no body to read: neutral middle, the skill reads the page later
        proof = 1.5

    scope_hits = _has(text, p["scope"]["strong"])
    scope = 2 if len(scope_hits) >= 2 else 1 if scope_hits else 0
    if not desc and tier == 3:
        scope = 1.5

    yrs = years_required(desc)
    seniority = 1 if (yrs is None or yrs <= 5) else 0.5 if yrs == 6 else 0

    prio, where = location_priority(job, p)
    work_rule_flag = any(f[0] == "Work rule" for f in flags)
    work = 1 if prio >= 2 and not work_rule_flag else 0.5 if prio >= 1 else 0

    total = round(tier + proof + scope + seniority + work, 1)
    contract = bool(_has(f"{job.get('employment_type', '')} {text}", p["scope"]["contract"]))
    return {
        "score": 0 if fails else total,
        "rubric": f"Role {tier} · Proof {proof} · Scope {scope} · Seniority {seniority} · Work rule {work} = {total}/10",
        "gates_failed": [f"{g}: {e}" for g, _, e in fails],
        "gates_flagged": [f"{g}: {e}" for g, _, e in flags],
        "proof_hits": proof_hits[:12],
        "scope_hits": scope_hits[:6],
        "location_priority": prio,
        "where": where,
        "contract_friendly": contract,
        "years_required": yrs,
    }
