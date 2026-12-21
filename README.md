# UK Job Pipeline

A UK job-search pipeline for candidates who will need Skilled Worker visa sponsorship. An LLM coding agent handles the judgement steps, while deterministic Python scripts handle discovery, filtering, linting, and tracking.

## How It Differs

Unlike auto-apply bots (such as AIHawk) and generic job trackers (such as job-ops):

- **Sponsor-register filtering**: Every job is checked against the UK Home Office register of licensed sponsors (`ja/sponsors.py`), plus hard-stop phrases such as "no sponsorship" or security clearance requirements.
- **Funded-startup discovery**: `startups.py` (`ja/funding.py`, `ja/ats.py`) reads UK tech funding news feeds, finds companies that raised recently, cross-checks them against the sponsor register, and pulls open roles from public Greenhouse/Lever/Ashby APIs.
- **No LinkedIn Easy Apply**: Applications go directly to the company's own ATS. `fetch_jd.py` pulls job descriptions from Greenhouse/Lever/Ashby.
- **Fact-grounded tailoring**: A cheaper "junior" model drafts CVs and cover letters, and a "senior" model checks every claim against `config/profile/cv.md` and `config/profile/confirmed_facts.md`. Nothing outward-facing is sent without human approval.
- **Machine-writing lint**: `humanise_lint.py` flags text that reads as machine-written using rules in `config/humanise.md`.
- **Referral outreach tracking**: `outreach.py` (`ja/outreach.py`) tracks referral contacts and enforces daily connection and comment caps.

## Pipeline

```text
discover (discover.py / startups.py)
  -> filter (sponsor register, salary floor, hard stops)
  -> review / score
  -> tailor (draft -> fact check -> humanise_lint.py -> PDF)
  -> human batch approval
  -> apply on company ATS + referral outreach (outreach.py)
  -> log (log_applied.py)
```

## Quick Start

Requires Python 3.11+ (uses `tomllib` from the standard library).

1. Copy the example configuration and profile files:

```powershell
Copy-Item config\settings.example.toml config\settings.toml
Copy-Item config\profile\cv.example.md config\profile\cv.md
Copy-Item config\profile\confirmed_facts.example.md config\profile\confirmed_facts.md
Copy-Item config\profile\answers_bank.example.md config\profile\answers_bank.md
```

2. Edit `config\settings.toml` and the `config\profile\*.md` files with your details.

3. Run the test suite:

```powershell
python -m unittest discover -s tests -p "test_*.py"
```

4. Example script commands:

```powershell
# Discover jobs from LinkedIn public guest pages
python discover.py --dry-run
python discover.py --max-details 20 --queries "Solutions Engineer,Product Manager"

# Discover funded UK startups and their open ATS roles
python startups.py --dry-run
python startups.py --max-pages 10 --no-ats
python startups.py --offline

# Fetch job descriptions from Greenhouse, Lever, or Ashby
python fetch_jd.py 2026-12-05 Acme https://boards.greenhouse.io/acme/jobs/12345

# Lint a tailored CV, cover letter, or outreach message
python humanise_lint.py output\cover.md --kind cover

# Manage referral outreach
python outreach.py status --company Acme
python outreach.py mark c-1a2b3c4d sent --note "Sent connection request"
python outreach.py approve-all --date 2026-12-05
python outreach.py drafts-md --date 2026-12-05
python outreach.py quota
python outreach.py due

# Log a submitted application
python log_applied.py Acme "Solutions Engineer" https://boards.greenhouse.io/acme/jobs/12345 output\resumes\2026\Dec\Acme_SE.pdf
```

## LinkedIn MCP server

`linkedin_mcp.py` exposes the LinkedIn and outreach parts of the pipeline as MCP tools, so Claude can call them directly instead of driving a browser for those steps.

| Tool | What it does |
| --- | --- |
| `linkedin_search_jobs` | Public guest job search (10 per page), with the title filter and already-applied flags applied |
| `linkedin_get_job` | Full description, criteria and company-site apply link for a job id or `/jobs/view/` URL, plus the pipeline's filter verdict |
| `check_uk_sponsor` | Home Office Skilled Worker sponsor register lookup |
| `outreach_add` / `outreach_list` / `outreach_mark` | Read and update `data/outreach.json` |
| `outreach_summary` | Today's remaining quota, per-company state, and companies ready to apply |
| `outreach_drafts_markdown` | Writes `shortlists/<date>-outreach.md` for batch approval |

Setup:

```powershell
pip install -r requirements-mcp.txt
# Claude Code picks up .mcp.json in the repo root automatically, or register it yourself:
claude mcp add uk-job-pipeline -- python linkedin_mcp.py
```

Guardrails built into the server:

- No LinkedIn login, cookies or passwords. Job data comes from the same public guest pages `discover.py` uses, with the same polite delays.
- `outreach_mark` refuses `approved`. You approve batches yourself with `python outreach.py approve-all`.
- `outreach_mark ... sent` is refused unless the item is approved and within today's `[networking]` cap.

Not covered: people search, connection requests, messages, comments and reading notifications. LinkedIn has no public API for these on personal accounts, so they still go through your logged-in browser (see `PLAYBOOK.md`).

## Configuration

Main sections in `config/settings.toml`:

| Section | Purpose |
| --- | --- |
| `[paths]` | Paths to master CV markdown, PDF output root, data directory, and shortlists. |
| `[search]` | LinkedIn search queries, locations, job age, page limits, and request delays. |
| `[filters]` | Salary floor, external-apply and sponsor requirements, excluded titles, and hard-stop regexes. |
| `[sponsor_aliases]` | Maps LinkedIn company names to exact names on the Home Office sponsor register. |
| `[answers]` | Standard answers for company ATS application forms. |
| `[networking]` | Referral outreach targets, daily connection/comment caps, and send mode. |
| `[startups]` | UKTN funding feed limits, round size bounds, currency rates, and ATS check delays. |

## Privacy

Personal files and generated outputs are excluded in `.gitignore` and must never be committed:

- `config/settings.toml`
- `config/profile/*.md` (except `config/profile/*.example.md`)
- `data/`, `applications/`, `outreach/`, `shortlists/`, `output/`, `*.pdf`
- `.venv/`, `.agy/`, `__pycache__/`, `*.pyc`

## Responsible Use

LinkedIn's terms prohibit automated scraping. `discover.py` reads public guest pages slowly and is used at your own risk. Respect rate limits, never automate CAPTCHAs, logins, or Easy Apply, and keep a human in the loop to approve every application and outreach message.

## Status and License

Personal project, working end-to-end, not a polished product.

MIT License. See [LICENSE](LICENSE).
