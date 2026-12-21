"""Tool implementations behind linkedin_mcp.py.

Kept free of any MCP import so they can be unit-tested directly. Every function
returns plain JSON-serialisable data.

Scope: LinkedIn public guest job pages (no login) + the local outreach tracker.
Nothing here signs in to LinkedIn or sends anything on LinkedIn. Approving a
batch stays with the human (`python outreach.py approve-all`).
"""
from __future__ import annotations

from dataclasses import asdict
import re
from datetime import date
from pathlib import Path
from typing import Callable

from ja.config import load_settings
from ja.filters import evaluate, load_applied, title_excluded
from ja.linkedin import LinkedInClient, LinkedInError
from ja.outreach import ACTIONS, RELATIONS, STATUSES, OutreachStore
from ja.sponsors import SponsorRegister, normalize

MAX_PAGE = 10                     # guest search returns 10 cards per page
MAX_DESCRIPTION_CHARS = 20000


class ToolError(Exception):
    """A user-facing error returned to the MCP client."""


class PipelineTools:
    def __init__(
        self,
        settings_loader: Callable[[], dict] = load_settings,
        client: LinkedInClient | None = None,
        sponsors: SponsorRegister | None = None,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._settings_loader = settings_loader
        self._client = client
        self._sponsors = sponsors
        self._sponsors_loaded = sponsors is not None
        self._today = today

    # ---- shared state -------------------------------------------------
    def settings(self) -> dict:
        return self._settings_loader()

    def _data_dir(self, cfg: dict) -> Path:
        return Path(cfg["paths"]["data_dir"])

    def _client_for(self, cfg: dict) -> LinkedInClient:
        if self._client is None:
            search = cfg.get("search", {})
            self._client = LinkedInClient(
                delay_min=float(search.get("delay_min_s", 4.0)),
                delay_max=float(search.get("delay_max_s", 9.0)),
            )
        return self._client

    def _sponsor_register(self, cfg: dict) -> SponsorRegister:
        if self._sponsors is None:
            self._sponsors = SponsorRegister(self._data_dir(cfg) / "cache")
        if not self._sponsors_loaded:
            self._sponsors.load()
            self._sponsors_loaded = True
        self._sponsors.aliases = {
            normalize(k): v for k, v in cfg.get("sponsor_aliases", {}).items()
        }
        return self._sponsors

    def _applied(self, cfg: dict) -> set[str]:
        data_dir = self._data_dir(cfg)
        ref = cfg["paths"].get("ref_registry")
        ref_path = Path(ref) if ref else data_dir / "applied.json"
        return load_applied(ref_path, data_dir / "applied.json")

    def _store(self, cfg: dict) -> OutreachStore:
        return OutreachStore(self._data_dir(cfg) / "outreach.json")

    # ---- jobs (public guest pages, no login) ---------------------------
    def search_jobs(
        self,
        query: str,
        location: str = "United Kingdom",
        posted_within_days: int | None = None,
        page: int = 1,
        apply_title_filter: bool = True,
    ) -> dict:
        if not query.strip():
            raise ToolError("query is required")
        if not 1 <= page <= MAX_PAGE:
            raise ToolError(f"page must be between 1 and {MAX_PAGE}")
        cfg = self.settings()
        if posted_within_days is None:
            posted_within_days = int(cfg.get("search", {}).get("jobage_days", 3))
        try:
            cards = self._client_for(cfg).search(query, location, posted_within_days, page)
        except LinkedInError as exc:
            raise ToolError(f"LinkedIn search failed: {exc}") from exc

        applied = self._applied(cfg)
        excludes = cfg.get("filters", {}).get("title_exclude", [])
        jobs, skipped = [], []
        for card in cards:
            item = asdict(card)
            if normalize(card.company or "") in applied:
                item["already_applied"] = True
            hit = title_excluded(card.title or "", excludes) if apply_title_filter else None
            if hit:
                skipped.append({"job_id": card.job_id, "title": card.title, "reason": f"title: {hit}"})
            else:
                jobs.append(item)
        return {
            "query": query,
            "location": location,
            "page": page,
            "has_more": len(cards) >= 10,
            "jobs": jobs,
            "skipped_by_title_filter": skipped,
        }

    def get_job(self, job_id: str, check_filters: bool = True) -> dict:
        m = re.search(r"(?:/jobs/view/(?:[^/?#]*?-)?|currentJobId=|^)(\d{6,})(?:\D|$)", job_id.strip())
        if not m:
            raise ToolError("job_id must be the numeric LinkedIn job id or a /jobs/view/<id> URL")
        job_id = m.group(1)
        cfg = self.settings()
        try:
            detail = self._client_for(cfg).detail(job_id)
        except LinkedInError as exc:
            raise ToolError(f"LinkedIn job fetch failed: {exc}") from exc

        job = asdict(detail)
        job["linkedin_url"] = f"https://www.linkedin.com/jobs/view/{job_id}"
        if len(job["description"]) > MAX_DESCRIPTION_CHARS:
            job["description"] = job["description"][:MAX_DESCRIPTION_CHARS] + " …[truncated]"
        if check_filters:
            sponsors = None
            sponsor_note = None
            if cfg.get("filters", {}).get("require_uk_sponsor", False):
                try:
                    sponsors = self._sponsor_register(cfg)
                except Exception as exc:  # network / GOV.UK layout change
                    sponsor_note = f"sponsor register unavailable, not checked: {exc}"
            verdict = evaluate(asdict(detail), cfg, self._applied(cfg), sponsors)
            job["filter"] = {
                "keep": verdict.keep,
                "reasons": verdict.reasons + ([sponsor_note] if sponsor_note else []),
                "salary_gbp_max": verdict.salary_gbp_max,
            }
        return job

    def check_sponsor(self, company: str) -> dict:
        if not company.strip():
            raise ToolError("company is required")
        cfg = self.settings()
        try:
            matches = self._sponsor_register(cfg).match(company)
        except Exception as exc:
            raise ToolError(f"Could not load the Home Office sponsor register: {exc}") from exc
        return {
            "company": company,
            "licensed": bool(matches),
            "needs_verification": bool(matches) and matches[0].get("match") == "fuzzy",
            "matches": matches[:10],
        }

    # ---- outreach tracker (local data/outreach.json) -------------------
    def outreach_add(
        self,
        company: str,
        name: str,
        profile_url: str,
        relation: str,
        action: str,
        text: str = "",
        headline: str = "",
        job_ids: list[str] | None = None,
        post_url: str | None = None,
        notes: str = "",
    ) -> dict:
        cfg = self.settings()
        store = self._store(cfg)
        max_note = int(cfg.get("networking", {}).get("connect_note_max_chars", 200))
        try:
            contact = store.add(
                connect_note_max_chars=max_note,
                company=company,
                name=name,
                profile_url=profile_url,
                relation=relation,
                action=action,
                text=text,
                headline=headline,
                job_ids=job_ids or [],
                post_url=post_url,
                notes=notes,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        store.save()
        return contact

    def outreach_list(self, company: str | None = None, status: str | None = None) -> dict:
        if status is not None and status not in STATUSES:
            raise ToolError(f"status must be one of {STATUSES}")
        contacts = self._store(self.settings()).contacts
        if company:
            contacts = [c for c in contacts if c.get("company") == company]
        if status:
            contacts = [c for c in contacts if c.get("status") == status]
        return {"count": len(contacts), "contacts": contacts}

    def outreach_mark(self, contact_id: str, status: str, note: str = "") -> dict:
        if status not in STATUSES:
            raise ToolError(f"status must be one of {STATUSES}")
        if status == "approved":
            raise ToolError(
                "Approval is the user's decision: they run `python outreach.py approve-all --date <date>`."
            )
        cfg = self.settings()
        store = self._store(cfg)
        contact = next((c for c in store.contacts if c.get("id") == contact_id), None)
        if contact is None:
            raise ToolError(f"Contact not found: {contact_id}")
        if status == "sent":
            if contact.get("status") != "approved":
                raise ToolError(
                    f"{contact_id} is '{contact.get('status')}', not 'approved'; only approved items may be sent."
                )
            action = contact.get("action")
            quota = store.remaining_quota(cfg, self._today())
            if action in quota and quota[action] <= 0:
                raise ToolError(f"Daily {action} quota is used up; send it tomorrow.")
        updated = store.set_status(contact_id, status, note=note)
        store.save()
        return updated

    def outreach_summary(self) -> dict:
        cfg = self.settings()
        store = self._store(cfg)
        today = self._today()
        wait_days = int(cfg.get("networking", {}).get("referral_wait_days", 3))
        companies: list[str] = []
        for c in store.contacts:
            comp = c.get("company", "")
            if comp and comp not in companies:
                companies.append(comp)
        states = {comp: store.company_state(comp, today, wait_days) for comp in companies}
        return {
            "date": today.isoformat(),
            "remaining_quota": store.remaining_quota(cfg, today),
            "ready_to_apply": [c for c, s in states.items() if s in {"referred", "replied", "apply_now"}],
            "company_states": states,
        }

    def outreach_drafts_markdown(self, target_date: str | None = None) -> dict:
        from outreach import cmd_drafts_md   # repo-root CLI module

        cfg = self.settings()
        target = target_date or self._today().isoformat()
        try:
            date.fromisoformat(target)
        except ValueError as exc:
            raise ToolError("target_date must be YYYY-MM-DD") from exc
        out = cmd_drafts_md(
            self._store(cfg), cfg, target, Path(cfg["paths"]["shortlist_dir"]), today=self._today()
        )
        return {"path": str(out), "markdown": out.read_text(encoding="utf-8")}


ENUMS = {"relations": RELATIONS, "actions": ACTIONS, "statuses": STATUSES}
