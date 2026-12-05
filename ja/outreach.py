from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import date, datetime
from pathlib import Path

RELATIONS = (
    "first_degree_at_company",
    "peer_same_role",
    "alumni",
    "post_engagement",
)
ACTIONS = ("connect", "message", "comment")
STATUSES = (
    "drafted",
    "approved",
    "sent",
    "accepted",
    "replied",
    "referred",
    "declined",
    "skipped",
    "failed",
)
READY_STATES = {"referred", "replied", "apply_now"}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class OutreachStore:
    """Persistent store for LinkedIn referral outreach contacts."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.contacts: list[dict] = []
        if self.path.exists():
            with self.path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("contacts"), list):
                self.contacts = data["contacts"]

    def save(self) -> None:
        """Atomically write outreach.json via a temporary file + replace."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".outreach_", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"contacts": self.contacts}, f, indent=2, ensure_ascii=False)
                f.write("\n")
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def add(self, *, connect_note_max_chars: int = 200, **fields) -> dict:
        """Add a drafted contact, validating enums, note length, and duplicates."""
        relation = fields.get("relation")
        if relation not in RELATIONS:
            raise ValueError(f"Invalid relation {relation!r}; expected one of {RELATIONS}")

        action = fields.get("action")
        if action not in ACTIONS:
            raise ValueError(f"Invalid action {action!r}; expected one of {ACTIONS}")

        text = fields.get("text", "") or ""
        if action == "connect" and len(text) > connect_note_max_chars:
            raise ValueError(
                f"Connect note length {len(text)} exceeds max {connect_note_max_chars}"
            )

        profile_url = fields.get("profile_url", "")
        company = fields.get("company", "")
        for existing in self.contacts:
            if (
                existing.get("profile_url") == profile_url
                and existing.get("action") == action
                and existing.get("company") == company
            ):
                return existing

        contact = {
            "id": f"c-{uuid.uuid4().hex[:8]}",
            "company": company,
            "job_ids": list(fields.get("job_ids") or []),
            "name": fields.get("name", ""),
            "profile_url": profile_url,
            "headline": fields.get("headline", ""),
            "relation": relation,
            "action": action,
            "text": text,
            "post_url": fields.get("post_url", None),
            "status": "drafted",
            "history": [{"status": "drafted", "at": _now_iso()}],
            "notes": fields.get("notes", ""),
        }
        self.contacts.append(contact)
        return contact

    def set_status(self, contact_id: str, status: str, note: str = "") -> dict:
        """Update a contact's status and append a timestamped history entry."""
        if status not in STATUSES:
            raise ValueError(f"Invalid status {status!r}; expected one of {STATUSES}")

        for contact in self.contacts:
            if contact.get("id") == contact_id:
                contact["status"] = status
                contact.setdefault("history", []).append(
                    {"status": status, "at": _now_iso()}
                )
                if note:
                    existing_note = contact.get("notes", "")
                    contact["notes"] = f"{existing_note}; {note}" if existing_note else note
                return contact

        raise KeyError(f"Contact not found: {contact_id}")

    def by_company(self, company: str) -> list[dict]:
        """Return all contacts for a given company."""
        return [c for c in self.contacts if c.get("company") == company]

    def sent_today(self, action: str, today: date) -> int:
        """Count history entries with status=='sent' on `today` for `action`."""
        today_str = today.isoformat()
        count = 0
        for contact in self.contacts:
            if contact.get("action") != action:
                continue
            for entry in contact.get("history", []):
                if entry.get("status") == "sent" and str(entry.get("at", ""))[:10] == today_str:
                    count += 1
        return count

    def remaining_quota(self, settings: dict, today: date) -> dict[str, int]:
        """Return remaining daily quota for connect and comment actions."""
        net = settings.get("networking", {})
        max_connects = int(net.get("max_connects_per_day", 18))
        max_comments = int(net.get("max_comments_per_day", 5))
        return {
            "connect": max(0, max_connects - self.sent_today("connect", today)),
            "comment": max(0, max_comments - self.sent_today("comment", today)),
        }

    def _latest_send_date(self, contacts: list[dict]) -> date | None:
        latest: date | None = None
        for contact in contacts:
            if contact.get("status") not in {"sent", "accepted"}:
                continue
            if contact.get("action") == "comment":   # comments are engagement, not a referral ask
                continue
            sent_dates = [
                date.fromisoformat(str(e["at"])[:10])
                for e in contact.get("history", [])
                if e.get("status") == "sent" and e.get("at")
            ]
            if not sent_dates and contact.get("history"):
                last_at = contact["history"][-1].get("at")
                if last_at:
                    sent_dates = [date.fromisoformat(str(last_at)[:10])]
            for d in sent_dates:
                if latest is None or d > latest:
                    latest = d
        return latest

    def company_state(self, company: str, today: date, wait_days: int) -> str:
        """Compute the outreach state for a company."""
        contacts = self.by_company(company)
        if any(c.get("status") == "referred" for c in contacts):
            return "referred"
        if any(c.get("status") == "replied" for c in contacts):
            return "replied"
        latest_send = self._latest_send_date(contacts)
        if latest_send is not None:
            if (today - latest_send).days >= wait_days:
                return "apply_now"
            return "waiting"
        if any(c.get("status") == "declined" for c in contacts):
            return "apply_now"   # every ask was declined: don't wait, apply directly
        return "no_outreach"

    def ready_to_apply(self, today: date, wait_days: int) -> list[str]:
        """Return companies whose state is in READY_STATES."""
        seen: list[str] = []
        for c in self.contacts:
            comp = c.get("company", "")
            if comp and comp not in seen:
                seen.append(comp)
        return [
            comp
            for comp in seen
            if self.company_state(comp, today, wait_days) in READY_STATES
        ]
