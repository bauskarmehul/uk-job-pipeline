from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from ja.ats import lookup_company_roles
from ja.config import load_settings
from ja.funding import (
    extract_item,
    fetch_funding_items,
    filter_and_dedupe,
    score_startup,
)
from ja.sponsors import SponsorRegister, normalize


def _format_gbp(amount: float | None) -> str:
    if amount is None:
        return "—"
    if amount >= 1_000_000_000:
        return f"£{amount / 1_000_000_000:.2f}bn".rstrip("0").rstrip(".")
    if amount >= 1_000_000:
        val = f"{amount / 1_000_000:.1f}"
        if val.endswith(".0"):
            val = val[:-2]
        return f"£{val}m"
    if amount >= 1_000:
        return f"£{round(amount / 1_000):,}k"
    return f"£{round(amount):,}"


def _format_sponsor(sponsor: dict[str, str]) -> str:
    status = sponsor.get("status")
    if status == "exact":
        rating = sponsor.get("rating") or "Skilled Worker"
        return f"✅ {rating}"
    if status == "verify":
        name = sponsor.get("name") or ""
        town = sponsor.get("town") or ""
        return f"⚠️ VERIFY: {name}, {town}".strip(", ")
    return "—"


def _format_roles(entry: dict[str, Any]) -> str:
    roles = entry.get("matching_roles") or []
    if roles:
        parts = []
        for r in roles:
            title = (r.get("title") or "").replace("|", "\\|")
            url = r.get("url") or ""
            parts.append(f"[{title}]({url})" if url else title)
        return ", ".join(parts)
    ats = entry.get("ats")
    if ats:
        return f"_{ats['provider']}: {ats['total_jobs']} jobs (0 match)_"
    return "—"


def format_shortlist_md(
    today_str: str,
    shortlist: list[dict[str, Any]],
    shortlist_size: int,
    counts: dict[str, int],
) -> str:
    lines: list[str] = [
        f"# Funded UK Startups Shortlist — {today_str}",
        "",
    ]

    top_rows = shortlist[:shortlist_size]
    if top_rows:
        lines.append(
            "| # | Company | Round | £ | Date | Sponsor | Open matching roles (linked) | Score | Source |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for idx, row in enumerate(top_rows, 1):
            company = (row.get("company") or "").replace("|", "\\|")
            link = row.get("link") or ""
            comp_cell = f"[{company}]({link})" if link else company
            rnd = (row.get("latest_round") or "—").replace("|", "\\|")
            amt = _format_gbp(row.get("amount_gbp"))
            date_str = row.get("date") or "—"
            sponsor_cell = _format_sponsor(row.get("sponsor") or {}).replace("|", "\\|")
            roles_cell = _format_roles(row).replace("|", "\\|")
            score = row.get("score", 0)
            source = (row.get("source") or "").replace("|", "\\|")
            lines.append(
                f"| {idx} | {comp_cell} | {rnd} | {amt} | {date_str} | "
                f"{sponsor_cell} | {roles_cell} | {score} | {source} |"
            )
    else:
        lines.append("_No qualifying UK-sponsor startups found in this run._")

    lines.extend([
        "",
        "## Summary Counts",
        f"- Items fetched: {counts['fetched']}",
        f"- Parsed (company identified): {counts['parsed']}",
        f"- After filters & dedupe: {counts['filtered']}",
        f"- Sponsor exact: {counts['sponsor_exact']}",
        f"- Sponsor verify (fuzzy): {counts['sponsor_verify']}",
        f"- Sponsor none: {counts['sponsor_none']}",
        f"- Unparsed: {counts['unparsed']}",
    ])

    return "\n".join(lines).rstrip() + "\n"


def _check_sponsor(company: str, sponsors: SponsorRegister) -> dict[str, str]:
    matches = sponsors.match(company)
    if not matches:
        return {"status": "none", "name": "", "town": "", "rating": ""}
    top = matches[0]
    status = "verify" if top.get("match") == "fuzzy" else "exact"
    return {
        "status": status,
        "name": top.get("name", ""),
        "town": top.get("town", ""),
        "rating": top.get("rating", ""),
    }


def _shortlist_record(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "company": entry.get("company"),
        "rounds": entry.get("rounds", []),
        "latest_round": entry.get("latest_round"),
        "amount_gbp": entry.get("amount_gbp"),
        "date": entry.get("date"),
        "link": entry.get("link"),
        "source": entry.get("source"),
        "sponsor": entry.get("sponsor"),
        "ats": entry.get("ats"),
        "matching_roles": entry.get("matching_roles", []),
        "score": entry.get("score", 0),
    }


def run_startups(
    *,
    settings: dict | None = None,
    sponsors: SponsorRegister | None = None,
    max_pages: int | None = None,
    no_ats: bool = False,
    offline: bool = False,
    dry_run: bool = False,
    today: dt.date | None = None,
) -> dict[str, Any]:
    cfg = settings if settings is not None else load_settings()
    paths_cfg = cfg["paths"]
    startups_cfg = cfg["startups"]
    filters_cfg = cfg.get("filters", {})

    data_dir = Path(paths_cfg["data_dir"])
    cache_dir = data_dir / "cache"
    shortlist_dir = Path(paths_cfg["shortlist_dir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    shortlist_dir.mkdir(parents=True, exist_ok=True)

    ref_date = today or dt.date.today()
    today_str = ref_date.isoformat()

    if sponsors is None:
        sponsors = SponsorRegister(cache_dir)
        print("Loading sponsor register...", flush=True)
        sponsors.load()
    sponsors.aliases = {normalize(k): v for k, v in cfg.get("sponsor_aliases", {}).items()}

    pages = max_pages if max_pages is not None else int(startups_cfg.get("max_pages", 40))
    max_age_months = int(startups_cfg.get("max_age_months", 18))
    min_amount_gbp = float(startups_cfg.get("min_amount_gbp", 3_000_000))
    max_amount_gbp = float(startups_cfg.get("max_amount_gbp", 500_000_000))
    exclude_rounds = list(startups_cfg.get("exclude_rounds", ["grant", "debt"]))
    cache_hours = float(startups_cfg.get("cache_hours", 24))
    delay_min_s = float(startups_cfg.get("delay_min_s", 2.0))
    delay_max_s = float(startups_cfg.get("delay_max_s", 4.0))
    ats_delay_s = float(startups_cfg.get("ats_delay_s", 1.0))
    usd_gbp = float(startups_cfg.get("usd_gbp", 0.79))
    eur_gbp = float(startups_cfg.get("eur_gbp", 0.85))
    shortlist_size = int(startups_cfg.get("shortlist_size", 25))
    role_keywords = list(startups_cfg.get("role_keywords", []))
    title_exclude = list(filters_cfg.get("title_exclude", []))

    raw_items = fetch_funding_items(
        cache_dir,
        max_pages=pages,
        max_age_months=max_age_months,
        cache_hours=cache_hours,
        delay_min_s=delay_min_s,
        delay_max_s=delay_max_s,
        offline=offline,
        today=ref_date,
    )

    extracted = [extract_item(it, usd_gbp=usd_gbp, eur_gbp=eur_gbp) for it in raw_items]
    parsed = [it for it in extracted if it.get("company")]
    unparsed = [
        {
            "title": it.get("title"),
            "link": it.get("link"),
            "source": it.get("source"),
            "date": it.get("date"),
            "amount_gbp": it.get("amount_gbp"),
            "round": it.get("round"),
        }
        for it in extracted
        if not it.get("company")
    ]

    filtered = filter_and_dedupe(
        parsed,
        max_age_months=max_age_months,
        min_amount_gbp=min_amount_gbp,
        max_amount_gbp=max_amount_gbp,
        exclude_rounds=exclude_rounds,
        today=ref_date,
    )

    shortlist: list[dict[str, Any]] = []
    not_sponsor: list[dict[str, Any]] = []
    sponsor_exact = 0
    sponsor_verify = 0

    for entry in filtered:
        sponsor = _check_sponsor(entry["company"], sponsors)
        entry["sponsor"] = sponsor

        if sponsor["status"] == "none":
            entry["ats"] = None
            entry["matching_roles"] = []
            entry["score"] = score_startup(entry, today=ref_date)
            not_sponsor.append(_shortlist_record(entry))
            continue

        if sponsor["status"] == "exact":
            sponsor_exact += 1
        else:
            sponsor_verify += 1

        if no_ats:
            ats_info, matching_roles = None, []
        else:
            print(f"Checking ATS for {entry['company']}...", flush=True)
            ats_info, matching_roles = lookup_company_roles(
                entry["company"],
                role_keywords=role_keywords,
                title_exclude=title_exclude,
                ats_delay_s=ats_delay_s,
            )

        entry["ats"] = ats_info
        entry["matching_roles"] = matching_roles
        entry["score"] = score_startup(entry, today=ref_date)
        shortlist.append(_shortlist_record(entry))

    shortlist.sort(
        key=lambda x: (
            x.get("score", 0),
            x.get("date") or "",
            x.get("amount_gbp") or 0.0,
        ),
        reverse=True,
    )

    counts = {
        "fetched": len(raw_items),
        "parsed": len(parsed),
        "filtered": len(filtered),
        "sponsor_exact": sponsor_exact,
        "sponsor_verify": sponsor_verify,
        "sponsor_none": len(not_sponsor),
        "unparsed": len(unparsed),
    }

    if not dry_run:
        json_path = data_dir / "startups.json"
        payload = {
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(),
            "shortlist": shortlist,
            "not_sponsor": not_sponsor,
            "unparsed": unparsed,
        }
        with json_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
            f.write("\n")

        md_path = shortlist_dir / f"startups-{today_str}.md"
        md_text = format_shortlist_md(today_str, shortlist, shortlist_size, counts)
        with md_path.open("w", encoding="utf-8") as f:
            f.write(md_text)

    prefix = "[DRY RUN] " if dry_run else ""
    print(
        f"{prefix}Done: fetched={counts['fetched']} parsed={counts['parsed']} "
        f"filtered={counts['filtered']} sponsor_exact={counts['sponsor_exact']} "
        f"sponsor_verify={counts['sponsor_verify']} sponsor_none={counts['sponsor_none']} "
        f"unparsed={counts['unparsed']}",
        flush=True,
    )

    return counts


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Discover funded UK startups on the sponsor register.")
    parser.add_argument("--max-pages", type=int, default=None, help="Max UKTN RSS pages to fetch.")
    parser.add_argument("--no-ats", action="store_true", help="Skip Greenhouse/Lever/Ashby ATS checks.")
    parser.add_argument("--offline", action="store_true", help="Use cached RSS feeds only.")
    parser.add_argument("--dry-run", action="store_true", help="Print summary without writing files.")
    args = parser.parse_args(argv)

    run_startups(
        max_pages=args.max_pages,
        no_ats=args.no_ats,
        offline=args.offline,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
