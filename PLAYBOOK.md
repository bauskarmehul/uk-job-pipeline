# Daily playbook

Claude runs this each day. Python scripts do the deterministic parts; Claude does judgment and Chrome work.
agy (junior) drafts documents/messages; Claude reviews everything before the user sees it.

## Ground rules
- Visibility: every agy run is tagged **[agy: model]** in Claude's message and logged in `AGY_LOG.md`;
  every defect found (and its fix) goes in `IMPROVEMENTS.md`.
- Nothing outward-facing (connection request, message, comment, application) happens before the user
  approves that day's batch. Approval covers exactly the items listed in that day's files, nothing else.
- LinkedIn: discovery via `discover.py` (public pages, no login). For ad-hoc job lookups, sponsor checks and
  outreach tracking, prefer the `uk-job-pipeline` MCP tools (`linkedin_mcp.py`) over Chrome or shell commands. Networking via the user's logged-in Chrome,
  human pace (≥ 30–90 s between sends), within `[networking]` caps. **On any LinkedIn warning, restriction
  notice, CAPTCHA or "unusual activity" page: stop all LinkedIn actions and tell the user. Never work around it.**
- Never Easy Apply. Applications only on the company's own site/ATS.
- Never type passwords or create accounts. If an ATS needs sign-in/account creation, leave it for the user.
- Job titles/dates in CVs come from `cv_md` exactly — tailor wording, never titles or dates.

## Day 1 — morning: build the batch
1. **Discover:** `python discover.py` → `shortlists/<date>-draft.md`, `data/candidates/<date>.json`.
2. **Review & score (Claude):** read each kept job's description. Drop recruiters/agencies, VERIFY-flagged
   sponsors that are a different company, roles that are poor fit. Score fit 1–10 vs `cv_md` + profile.
   Pick top 5–10 → `shortlists/<date>.md` (company, role, fit score, 2-line why, salary/sponsor notes).
3. **People-finder (Claude in Chrome, read-only):** for each shortlisted company, up to
   `people_per_company` people, in priority order:
   1. 1st-degree connections at the company:
      `https://www.linkedin.com/search/results/people/?network=%5B%22F%22%5D&keywords=<Company>`
   2. Peers in the same role at the company (title keywords + company), 2nd degree preferred.
   3. Alumni at the company: the schools/employers in `alumni_schools`.
   Also note 1–2 leaders (hiring manager / team lead) whose recent posts are worth a comment.
   Record each with `OutreachStore.add(...)` as `drafted` (relation, profile_url, headline).
4. **Draft messages (agy drafts, Claude edits):**
   - 1st-degree → `message`: short, specific referral ask naming the role + job link.
   - Others → `connect` with note ≤ 200 chars (no ask in the note; the referral ask follows after acceptance).
   - `comment` on a recent post (≤ 5/day): substantive, specific to the post, no self-promotion, no ask.
5. **Tailor documents** for each shortlisted job (agy drafts, Claude reviews): CV + cover letter HTML →
   PDFs in `resumes/<YYYY>/<Mon>/<Name>_<Role>_<Company>_CV.pdf` / `_Cover_Letter.pdf`, plus
   `<Company>_<Role>_Application_Form_Answers.txt` using `[answers]`.
   **Humanise gate:** every CV, cover letter and LinkedIn message follows `config/humanise.md` and must pass
   `python humanise_lint.py <file>` (zero errors) before Claude's final read-through and before PDF compile.
6. `python outreach.py drafts-md --date <date>` → `shortlists/<date>-outreach.md`.
7. **Ask the user for ONE batch approval** covering `shortlists/<date>.md` + `<date>-outreach.md`.
   They may strike items; only approved items proceed.

## Day 1 — after approval
8. `python outreach.py approve-all --date <date>` (then `mark <id> skipped` for anything struck).
9. **Send (Claude in Chrome):** approved items only, respecting `python outreach.py quota`. After each send:
   `python outreach.py mark <id> sent`. Failure → `mark <id> failed --note "..."`.
10. **Apply immediately** only for companies where outreach is not possible (no people found) — others wait
    for referral or the `referral_wait_days` fallback.

## Every day: follow-ups
11. Check LinkedIn notifications/messages for accepted invites and replies → `mark <id> accepted|replied|referred|declined`.
    After an `accepted` connect: draft the referral-ask message → goes into that day's approval batch.
12. `python outreach.py due` → companies ready to apply (referred / replied / no reply after 3 days).
    Apply on the company site (Claude in Chrome fills the form; submit was approved in the batch that
    shortlisted the job). If a referrer gave a referral link or name, use it.
13. Log every submitted application to `data/applied.json` (and tracker), so discovery skips the company.
