# Third-party code and data

| Source | Used for | License |
|---|---|---|
| [mherzog4/job-boards](https://github.com/mherzog4/job-boards) | `vendor/job_boards/` unchanged: every public Ashby, Greenhouse and Lever board | MIT, © 2026 Matt Herzog (`vendor/job_boards/LICENSE`) |
| [meetshukla/JobSearch-MCP](https://github.com/meetshukla/JobSearch-MCP) | Workday reader ported to Python (`hunter/sources/workday.py`), Workday tenant list (`config/workday.toml`), extra board slugs for the seed | MIT, © 2026 Meet Shukla |
| [colophon-group/jobseek](https://github.com/colophon-group/jobseek) | Job Seek public API (`hunter/sources/jseek.py`); also used by Claude as the Jseek connector | Code MIT; job data CC BY-NC 4.0 (personal, non-commercial use, credit Job Seek). Its board registry (`apps/crawler/data/boards.csv`) added ~3,600 Ashby/Greenhouse/Lever boards to `vendor/job_boards/boards.seed.json` |
| [ceeyang/jobboard](https://github.com/ceeyang/jobboard) | Reference only: which remote boards to read and how its GitHub Actions setup works. No code copied (the repo has no license file) | none published |

Remote boards read through their public APIs or RSS: RemoteOK, Remotive, Himalayas, JobsCollider,
We Work Remotely, Arbeitnow, Jobicy, Working Nomads, Hacker News "Who is hiring". Every job keeps
the board's own link, and each board is called once a day.
