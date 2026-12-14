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
    sales = [m.group(0) for m in re.finditer(r"\bquota\b|\bOTE\b|on-target earnings|close (new )?deals|closing deals|"
                       r"sales leader|lead,? (and )?coach(es)? (the )?sales|sales team|account executive|"
                       r"\bAEs?\b|book of business|carry a (number|target)|revenue target", text, re.I)]
    if len(set(s.lower() for s in sales)) >= 3:
        out.append(("Role type", "FAIL", "sales role: " + ", ".join(sorted(set(sales))[:4])))
    reg, where = region(job)
    if reg == "elsewhere":
        out.append(("Work rule", "FAIL", f"based outside Europe/MENA: {where}"))
    elif reg == "unknown":
        out.append(("Work rule", "FLAG", where))

    for phrase in g["flag_regions"]:
        m = re.search(re.escape(phrase), text, re.I)
        if m:
            out.append(("Work rule", "FLAG", _line(text, m)))
            break
    return out


# ------------------------------------------------------------------ where
_FR = r"france|paris|lyon|marseille|toulouse|bordeaux|lille|nantes|montpellier|nice|station f|[iî]le-de-france"
_EU = (r"europe|european|emea|\beu\b|eea|united kingdom|\buk\b|england|london|ireland|dublin|germany|berlin|munich|"
       r"hamburg|italy|italia|rome|roma|milan|spain|madrid|barcelona|portugal|lisbon|porto|netherlands|amsterdam|"
       r"belgium|brussels|luxembourg|switzerland|zurich|geneva|austria|vienna|sweden|stockholm|denmark|copenhagen|"
       r"norway|oslo|finland|helsinki|poland|warsaw|krakow|czech|prague|romania|bucharest|greece|athens|estonia|"
       r"tallinn|latvia|lithuania|hungary|budapest|croatia|bulgaria|cyprus|malta|cet\b|cest|gmt\+1|utc\+1")
_MENA = (r"mena|middle east|north africa|africa|tunisia|tunis|morocco|casablanca|egypt|cairo|algeria|uae|dubai|"
         r"abu dhabi|saudi|riyadh|qatar|doha|kuwait|bahrain|oman|jordan|lebanon|nigeria|lagos|kenya|nairobi|"
         r"senegal|dakar|ghana|south africa|cape town|johannesburg|turkey|istanbul|israel|tel aviv")
_WORLD = r"worldwide|anywhere|global(ly)?\b|any location|all locations|work from anywhere|fully distributed"
_ELSEWHERE = (r"united states|\busa\b|u\.s\.|\bus\b|\bus-|america|canada|toronto|vancouver|montreal|new york|"
              r"\bnyc\b|san francisco|bay area|san mateo|palo alto|mountain view|seattle|boston|austin|chicago|"
              r"los angeles|denver|miami|atlanta|dallas|houston|washington|california|texas|colorado|"
              r"massachusetts|florida|georgia|illinois|montana|utah|arizona|oregon|virginia|carolina|ohio|"
              r"pennsylvania|new jersey|latam|latin america|mexico|brazil|s[aã]o paulo|bogot[aá]|colombia|argentina|"
              r"chile|peru|el salvador|india|bangalore|bengaluru|mumbai|delhi|hyderabad|pune|singapore|"
              r"australia|sydney|melbourne|new zealand|japan|tokyo|korea|seoul|china|hong kong|taiwan|"
              r"philippines|manila|indonesia|jakarta|vietnam|thailand|bangkok|malaysia|pakistan|apac|"
              r"georgia|tbilisi|kazakhstan|kyrgyzstan|bishkek")
_REMOTE_FROM = re.compile(r"(remote|work from|based (anywhere )?in|hire (in|from)|open to (candidates|applicants) (in|from)|"
                          r"location)[^.\n]{0,60}\b(" + _EU + "|" + _MENA + "|" + _WORLD + r")", re.I)


def region(job: dict) -> tuple[str, str]:
    """Where the role can be done from: france / europe / mena / world / elsewhere / unknown."""
    loc = job.get("location", "") or ""
    desc = (job.get("description", "") or "")[:6000]
    remote = bool(job.get("remote")) or bool(re.search(r"remote|anywhere|distributed", loc, re.I))
    if re.search(_FR, loc, re.I):
        return "france", "France"
    if re.search(_WORLD, loc, re.I):
        return "world", "Remote · anywhere"
    if re.search(_MENA, loc, re.I):
        return "mena", "MENA/Africa" + (" · remote" if remote else "")
    if re.search(_EU, loc, re.I):
        return "europe", ("Remote · Europe/EMEA" if remote else "Europe (on-site/hybrid): " + loc[:40])
    if re.search(_ELSEWHERE, loc, re.I):
        m = _REMOTE_FROM.search(desc)
        if remote and m:  # e.g. "New York or remote in Europe"
            return "europe", "Remote · " + m.group(0)[:50]
        return "elsewhere", loc[:60]
    # location empty or just "Remote": read the description
    m = _REMOTE_FROM.search(desc)
    if m:
        hit = m.group(0).lower()
        if re.search(_WORLD, hit):
            return "world", "Remote · anywhere"
        if re.search(_MENA, hit):
            return "mena", "Remote · MENA/Africa"
        return "europe", "Remote · Europe/EMEA"
    if re.search(r"(remote|based)[^.\n]{0,40}\b(" + _ELSEWHERE + ")", desc, re.I):
        return "elsewhere", "Remote, region outside Europe/MENA"
    return "unknown", "Remote, region not stated" if remote else (loc[:60] or "Location not stated")


def location_priority(job: dict, p: dict) -> tuple[int, str]:
    """4 France · 3 remote/based in Europe, EMEA, MENA · 2 remote anywhere · 1 region unclear · 0 elsewhere."""
    reg, where = region(job)
    if reg == "france":
        return 4, where
    if reg in ("europe", "mena"):
        onsite_other = "on-site/hybrid" in where and not re.search(r"ital|rome|roma|milan", where, re.I)
        return (2 if onsite_other else 3), where
    if reg == "world":
        return 2, where
    if reg == "unknown":
        return 1, where
    return 0, where


# ------------------------------------------------------------------ score
def score(job: dict, p: dict, tier: int) -> dict:
    desc = job.get("description", "")
    text = f"{job.get('title', '')} {desc}"
    gates = gate(job, p)
    fails = [x for x in gates if x[1] == "FAIL"]
    flags = [x for x in gates if x[1] == "FLAG"]

    proof_hits = _has(text, p["proof"]["keywords"])
    proof = 0 if not desc else min(3, round(len(proof_hits) / 4.5, 1))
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
    work = 1 if prio >= 3 else 0.75 if prio == 2 else 0.5 if prio == 1 else 0
    if work_rule_flag:
        work = min(work, 0.5)

    total = round(tier + proof + scope + seniority + work, 1)
    etype = (job.get("employment_type") or "").lower()
    contract = bool(re.search(r"contract|freelance|part[- ]time|temporary|interim|fractional", etype)
                    or re.search(r"fractional|freelance|contractor|part[- ]time|\bcontract\b", job.get("title", ""), re.I)
                    or re.search(r"(open to|as a|on a|via a|b2b) (freelance|contractor|contract|fractional|part[- ]time)|"
                                 r"(freelance|contract|fractional|part[- ]time) (basis|role|position|engagement|contract)",
                                 desc, re.I))
    job_type = ("contract/freelance" if re.search(r"contract|freelance|fractional|interim|temporary", etype + " " + job.get("title", ""), re.I)
                else "part-time" if "part" in etype else "full-time" if "full" in etype else "not stated")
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
        "job_type": job_type,
        "rank": round((0 if fails else total) + {4: 0.6, 3: 0.3, 2: 0.15}.get(prio, 0), 2),
        "years_required": yrs,
    }
