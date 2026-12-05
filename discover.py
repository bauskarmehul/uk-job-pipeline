from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path

from ja.config import load_settings
from ja.filters import evaluate, load_applied, title_excluded
from ja.linkedin import JobCard, JobDetail, LinkedInClient, LinkedInError
from ja.sponsors import SponsorRegister, normalize
from ja.store import load_seen, save_seen


def _merge_candidates(path: Path, new_candidates: list[dict]) -> list[dict]:
    existing: list[dict] = []
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                existing = data
    by_id: dict[str, dict] = {c["job_id"]: c for c in existing if "job_id" in c}
    for c in new_candidates:
        by_id[c["job_id"]] = c
    return list(by_id.values())


def _format_draft_md(
    today_str: str,
    searched_count: int,
    new_count: int,
    pre_dropped_count: int,
    detailed_count: int,
    kept: list[dict],
    dropped_by_reason: dict[str, list[tuple[str, str]]],
) -> str:
    lines: list[str] = [
        f"# Shortlist Draft — {today_str}",
        "",
        "## Run Stats",
        f"- Searched (unique): {searched_count}",
        f"- New (unseen): {new_count}",
        f"- Pre-dropped: {pre_dropped_count}",
        f"- Detailed: {detailed_count}",
        f"- Kept: {len(kept)}",
        f"- Dropped total: {sum(len(v) for v in dropped_by_reason.values())}",
    ]
    if dropped_by_reason:
        lines.append("- Dropped by reason:")
        for reason in sorted(dropped_by_reason):
            lines.append(f"  - {reason}: {len(dropped_by_reason[reason])}")

    lines.extend(["", "## Kept Jobs", ""])
    if kept:
        lines.append("| # | Company | Title | Location | Notes | Apply link |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for idx, job in enumerate(kept, 1):
            company = (job.get("company") or "").replace("|", "\\|")
            title = (job.get("title") or "").replace("|", "\\|")
            location = (job.get("location") or "").replace("|", "\\|")
            notes = "; ".join(job.get("notes") or []).replace("|", "\\|")
            apply_url = job.get("apply_url") or job.get("linkedin_url") or ""
            apply_link = f"[Apply]({apply_url})" if apply_url else ""
            lines.append(f"| {idx} | {company} | {title} | {location} | {notes} | {apply_link} |")
    else:
        lines.append("_No jobs kept in this run._")

    lines.extend(["", "## Dropped", ""])
    if dropped_by_reason:
        for reason in sorted(dropped_by_reason):
            lines.append(f"### {reason} ({len(dropped_by_reason[reason])})")
            for company, title in dropped_by_reason[reason]:
                lines.append(f"- {company} — {title}")
            lines.append("")
    else:
        lines.append("_No jobs dropped._")

    return "\n".join(lines).rstrip() + "\n"


def _pre_filter(
    card: JobCard,
    settings: dict,
    applied: set[str],
    sponsors: SponsorRegister | None,
) -> str | None:
    filters_cfg = settings.get("filters", {})
    title = (card.title or "").strip()
    company = (card.company or "").strip()

    excludes = filters_cfg.get("title_exclude", [])
    if matched_term := title_excluded(title, excludes):
        return f"title: {matched_term}"

    comp_norm = normalize(company)
    if comp_norm and comp_norm in applied:
        return f"already applied: {company}"

    if filters_cfg.get("require_uk_sponsor", False) and sponsors is not None:
        if not sponsors.match(company):
            return "not on sponsor register"

    return None


def run_discover(
    *,
    settings: dict | None = None,
    client: LinkedInClient | None = None,
    sponsors: SponsorRegister | None = None,
    dry_run: bool = False,
    max_details: int | None = None,
    queries_override: list[str] | None = None,
    today: dt.date | None = None,
) -> dict:
    cfg = settings if settings is not None else load_settings()
    paths_cfg = cfg["paths"]
    search_cfg = cfg["search"]

    data_dir = Path(paths_cfg["data_dir"])
    cache_dir = data_dir / "cache"
    shortlist_dir = Path(paths_cfg["shortlist_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    shortlist_dir.mkdir(parents=True, exist_ok=True)

    today_str = (today or dt.date.today()).isoformat()

    if sponsors is None:
        sponsors = SponsorRegister(cache_dir)
        print("Loading sponsor register...", flush=True)
        sponsors.load()
    sponsors.aliases = {normalize(k): v for k, v in cfg.get("sponsor_aliases", {}).items()}

    applied = load_applied(Path(paths_cfg["ref_registry"]), data_dir / "applied.json")
    seen = load_seen(data_dir)

    if client is None:
        client = LinkedInClient(
            delay_min=float(search_cfg.get("delay_min_s", 4.0)),
            delay_max=float(search_cfg.get("delay_max_s", 9.0)),
        )

    queries = queries_override if queries_override is not None else list(search_cfg.get("queries", []))
    locations = list(search_cfg.get("locations", []))
    jobage_days = int(search_cfg.get("jobage_days", 3))
    max_pages = int(search_cfg.get("max_pages", 2))
    detail_cap = max_details if max_details is not None else int(search_cfg.get("max_details_per_run", 60))

    cards_by_id: dict[str, JobCard] = {}
    for query in queries:
        for location in locations:
            for page in range(1, max_pages + 1):
                print(f"Searching: {query!r} | {location} | page {page}...", flush=True)
                try:
                    page_cards = client.search(query, location, jobage_days, page)
                except LinkedInError as exc:
                    print(f"Search failed ({exc}); skipping rest of this query.", flush=True)
                    break
                for card in page_cards:
                    if card.job_id not in cards_by_id:
                        cards_by_id[card.job_id] = card
                if len(page_cards) < 10:
                    break

    unseen_cards = [c for jid, c in cards_by_id.items() if jid not in seen]

    dropped_by_reason: dict[str, list[tuple[str, str]]] = defaultdict(list)
    to_detail: list[JobCard] = []
    pre_dropped_count = 0

    for card in unseen_cards:
        reason = _pre_filter(card, cfg, applied, sponsors)
        if reason is not None:
            pre_dropped_count += 1
            dropped_by_reason[reason].append((card.company or "", card.title or ""))
            seen[card.job_id] = {
                "first_seen": today_str,
                "status": "dropped",
                "reason": reason,
            }
        else:
            to_detail.append(card)

    kept_candidates: list[dict] = []
    detailed_count = 0
    consecutive_errors = 0

    for card in to_detail[:detail_cap]:
        print(f"Fetching detail: {card.job_id} ({card.company} — {card.title})...", flush=True)
        try:
            detail: JobDetail = client.detail(card.job_id)
            consecutive_errors = 0
        except LinkedInError as exc:
            consecutive_errors += 1
            print(f"LinkedInError for {card.job_id}: {exc}", flush=True)
            if consecutive_errors >= 3:
                print("3 consecutive LinkedIn errors; stopping detail fetches.", flush=True)
                break
            continue

        detailed_count += 1
        job_dict = {
            "job_id": card.job_id,
            "title": detail.title or card.title,
            "company": detail.company or card.company,
            "location": detail.location or card.location,
            "posted": card.posted,
            "linkedin_url": card.url,
            "apply_url": detail.apply_url,
            "offsite": detail.offsite,
            "seniority": detail.seniority,
            "employment_type": detail.employment_type,
            "description": detail.description,
        }
        verdict = evaluate(job_dict, cfg, applied, sponsors)
        if verdict.keep:
            seen[card.job_id] = {
                "first_seen": today_str,
                "status": "kept",
                "reason": "",
            }
            kept_candidates.append({
                **job_dict,
                "notes": verdict.reasons,
                "salary_gbp_max": verdict.salary_gbp_max,
            })
        else:
            reason = "; ".join(verdict.reasons)
            seen[card.job_id] = {
                "first_seen": today_str,
                "status": "dropped",
                "reason": reason,
            }
            dropped_by_reason[reason].append((job_dict["company"] or "", job_dict["title"] or ""))

    if not dry_run:
        save_seen(data_dir, seen)

        candidates_dir = data_dir / "candidates"
        candidates_dir.mkdir(parents=True, exist_ok=True)
        candidates_path = candidates_dir / f"{today_str}.json"
        merged = _merge_candidates(candidates_path, kept_candidates)
        with candidates_path.open("w", encoding="utf-8") as f:
            json.dump(merged, f, indent=2, ensure_ascii=False)
            f.write("\n")

        draft_path = shortlist_dir / f"{today_str}-draft.md"
        draft_md = _format_draft_md(
            today_str=today_str,
            searched_count=len(cards_by_id),
            new_count=len(unseen_cards),
            pre_dropped_count=pre_dropped_count,
            detailed_count=detailed_count,
            kept=kept_candidates,
            dropped_by_reason=dropped_by_reason,
        )
        with draft_path.open("w", encoding="utf-8") as f:
            f.write(draft_md)

    prefix = "[DRY RUN] " if dry_run else ""
    print(
        f"{prefix}Done: searched={len(cards_by_id)} new={len(unseen_cards)} "
        f"pre_dropped={pre_dropped_count} detailed={detailed_count} kept={len(kept_candidates)}",
        flush=True,
    )

    return {
        "searched": len(cards_by_id),
        "new": len(unseen_cards),
        "pre_dropped": pre_dropped_count,
        "detailed": detailed_count,
        "kept": len(kept_candidates),
    }


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Daily LinkedIn job discovery and filtering.")
    parser.add_argument("--dry-run", action="store_true", help="Run without writing output files.")
    parser.add_argument("--max-details", type=int, default=None, help="Max job details to fetch.")
    parser.add_argument("--queries", type=str, default=None, help="Comma-separated search queries.")
    args = parser.parse_args(argv)

    queries_override = None
    if args.queries is not None:
        queries_override = [q.strip() for q in args.queries.split(",") if q.strip()]

    run_discover(
        dry_run=args.dry_run,
        max_details=args.max_details,
        queries_override=queries_override,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
