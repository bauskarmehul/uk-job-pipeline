from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from ja.config import load_settings
from ja.outreach import STATUSES, OutreachStore


def _ensure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def _unique_companies(store: OutreachStore) -> list[str]:
    seen: list[str] = []
    for c in store.contacts:
        comp = c.get("company", "")
        if comp and comp not in seen:
            seen.append(comp)
    return seen


def cmd_status(
    store: OutreachStore, today: date, wait_days: int, company: str | None = None
) -> str:
    companies = [company] if company else _unique_companies(store)
    if not companies:
        return "No outreach contacts recorded."

    lines = ["Company | State | Contacts", "---|---|---"]
    for comp in companies:
        contacts = store.by_company(comp)
        state = store.company_state(comp, today, wait_days)
        counts = Counter(c.get("status", "") for c in contacts)
        summary = ", ".join(f"{s}:{counts[s]}" for s in STATUSES if counts[s]) or "none"
        lines.append(f"{comp} | {state} | {summary}")
    return "\n".join(lines)


def cmd_quota(store: OutreachStore, settings: dict, today: date) -> str:
    rem = store.remaining_quota(settings, today)
    return (
        f"Remaining quota for {today.isoformat()}: "
        f"connect={rem['connect']}, comment={rem['comment']}"
    )


def cmd_due(store: OutreachStore, today: date, wait_days: int) -> str:
    companies = _unique_companies(store)
    ready: list[str] = []
    waiting: list[str] = []

    for comp in companies:
        state = store.company_state(comp, today, wait_days)
        if state in {"referred", "replied", "apply_now"}:
            reason = {
                "referred": "referral received",
                "replied": "contact replied",
                "apply_now": f"no reply after {wait_days}+ days",
            }[state]
            ready.append(f"- {comp}: {state} ({reason})")
        elif state == "waiting":
            latest = store._latest_send_date(store.by_company(comp))
            days_left = max(0, wait_days - (today - latest).days) if latest else wait_days
            waiting.append(f"- {comp}: waiting ({days_left}d left)")

    sections = ["Ready to apply:"]
    sections.extend(ready if ready else ["- (none)"])
    sections.append("")
    sections.append("Still waiting:")
    sections.extend(waiting if waiting else ["- (none)"])
    return "\n".join(sections)


def cmd_mark(store: OutreachStore, contact_id: str, status: str, note: str = "") -> str:
    contact = store.set_status(contact_id, status, note=note)
    store.save()
    return f"Updated {contact['id']} ({contact['name']} @ {contact['company']}) -> {status}"


def cmd_approve_all(store: OutreachStore, target_date: str) -> int:
    count = 0
    for contact in store.contacts:
        if contact.get("status") != "drafted":
            continue
        history = contact.get("history") or []
        if history and str(history[0].get("at", ""))[:10] == target_date:
            store.set_status(contact["id"], "approved")
            count += 1
    if count:
        store.save()
    return count


def build_drafts_md(
    store: OutreachStore, settings: dict, target_date: str, today: date | None = None
) -> str:
    ref_today = today or date.fromisoformat(target_date)
    rem = store.remaining_quota(settings, ref_today)

    drafts = [c for c in store.contacts if c.get("status") == "drafted"]
    drafted_connects = sum(1 for c in drafts if c.get("action") == "connect")

    lines = [
        f"# Outreach Drafts — {target_date}",
        "",
        f"Remaining quota ({ref_today.isoformat()}): "
        f"connect={rem['connect']}, comment={rem['comment']}",
    ]
    if drafted_connects > rem["connect"]:
        lines.append(
            f"WARNING: {drafted_connects} drafted connects exceed remaining connect quota ({rem['connect']})."
        )
    lines.append("")

    grouped: dict[str, list[dict]] = defaultdict(list)
    for c in drafts:
        grouped[c.get("company", "Unknown")].append(c)

    if not grouped:
        lines.append("_No drafted contacts._")
        return "\n".join(lines) + "\n"

    for comp, contacts in grouped.items():
        lines.append(f"## {comp}")
        lines.append("")
        for c in contacts:
            lines.append(
                f"- [ ] {c['id']} · {c['name']} ({c['relation']}) · {c['action']} · {c['profile_url']}"
            )
            text = c.get("text") or ""
            for tline in text.splitlines() or [""]:
                lines.append(f"  > {tline}")
            if c.get("action") == "comment" and c.get("post_url"):
                lines.append(f"  > Post: {c['post_url']}")
        lines.append("")

    return "\n".join(lines)


def cmd_drafts_md(
    store: OutreachStore,
    settings: dict,
    target_date: str,
    shortlist_dir: Path,
    today: date | None = None,
) -> Path:
    shortlist_dir.mkdir(parents=True, exist_ok=True)
    out_path = shortlist_dir / f"{target_date}-outreach.md"
    content = build_drafts_md(store, settings, target_date, today=today)
    out_path.write_text(content, encoding="utf-8")
    return out_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="LinkedIn referral outreach tracker")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show outreach status per company")
    p_status.add_argument("--company", help="Filter to a single company")

    sub.add_parser("quota", help="Show remaining daily connect/comment quota")
    sub.add_parser("due", help="Show companies ready to apply and waiting")

    p_mark = sub.add_parser("mark", help="Update a contact status")
    p_mark.add_argument("id", help="Contact ID (e.g. c-1a2b3c4d)")
    p_mark.add_argument("status", choices=STATUSES, help="New status")
    p_mark.add_argument("--note", default="", help="Optional note")

    p_approve = sub.add_parser(
        "approve-all", help="Approve all drafted contacts created on a date"
    )
    p_approve.add_argument("--date", required=True, help="Date YYYY-MM-DD")

    p_drafts = sub.add_parser(
        "drafts-md", help="Write drafted outreach contacts to shortlists/<date>-outreach.md"
    )
    p_drafts.add_argument("--date", required=True, help="Date YYYY-MM-DD")

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = load_settings()
    data_dir = Path(settings["paths"]["data_dir"])
    shortlist_dir = Path(settings["paths"]["shortlist_dir"])
    wait_days = int(settings.get("networking", {}).get("referral_wait_days", 3))
    today = date.today()

    store = OutreachStore(data_dir / "outreach.json")

    if args.command == "status":
        print(cmd_status(store, today, wait_days, company=args.company))
    elif args.command == "quota":
        print(cmd_quota(store, settings, today))
    elif args.command == "due":
        print(cmd_due(store, today, wait_days))
    elif args.command == "mark":
        print(cmd_mark(store, args.id, args.status, note=args.note))
    elif args.command == "approve-all":
        count = cmd_approve_all(store, args.date)
        print(f"Approved {count} drafted contact(s) from {args.date}.")
    elif args.command == "drafts-md":
        out = cmd_drafts_md(store, settings, args.date, shortlist_dir, today=today)
        print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
