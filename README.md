# job-hunter

Nessim's job agent, engine side. Every morning it searches every source below, keeps only the
roles in his lane, applies the job-hunter skill's gates and /10 rubric, and writes a shortlist.
Claude (the `job-hunter` skill) then reads each shortlisted role in full, confirms the score,
and prepares the application. Nothing is ever sent from here.

## What runs, in order

1. **Collect** (`hunter/sources/`)
   - **Company job boards** on Ashby, Greenhouse and Lever: ~13,000 companies, via the vendored
     [job-boards](https://github.com/mherzog4/job-boards) engine. This is where founding and
     early-stage roles live.
   - **Workday** career sites of big companies (`config/workday.toml`).
   - **Job Seek** (jseek.co): European company career pages, searched for Paris, France, Rome, Italy and remote.
   - **Remote boards**: RemoteOK, Remotive, Himalayas, JobsCollider, We Work Remotely (marketing),
     Arbeitnow, Jobicy, Working Nomads, HN Who's Hiring.
2. **Identify**: the title must be in the lane (founding / growth / partnerships / GTM / marketing)
   and not a deal-breaker (SDR, AE, RevOps, GTM engineer, VP/Director, intern…).
3. **Dedupe**: same company + same title = one role; the company's own ATS link wins.
4. **Enrich**: full description fetched only for roles in the lane.
5. **Gate**: posted within 60 days · max 6 years asked · no required language beyond EN/FR/AR ·
   no UK right-to-work or US-citizen lines · US-only/EU-only remote is a flag, not a drop.
6. **Score /10**: Role 3 · Proof 3 · Scope 2 · Seniority 1 · Work rule 1 (same rubric as the skill).
   Ties sort France → Italy → remote Europe/EMEA/Africa → relocation targets, contract-friendly first.
7. **Write**: `SHORTLIST.md` (7.5+, never shown before), `data/candidates.json` (6–7.4),
   `data/sources_status.json`, `data/seen.json`.

## Change what it looks for

Edit `config/profile.toml` (titles, gates, locations, proof words, Job Seek queries). Push, and
the workflow runs again.

## Run it

- Automatic: every day at 06:47 Tunis time (GitHub Actions, `.github/workflows/daily.yml`).
- By hand: Actions tab → *Daily job hunt* → *Run workflow*.
- Locally: `python -m hunter.run` (Python 3.11+, no dependencies). Tests: `python -m unittest discover tests`.

First run discovers every company board (~30 minutes); after that a run takes a few minutes.

Credits and licenses: [THIRD_PARTY.md](THIRD_PARTY.md).
