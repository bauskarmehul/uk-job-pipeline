from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from ja.filters import title_excluded

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_UK_OR_REMOTE_RE = re.compile(
    r"\b(uk|u\.k\.|united kingdom|london|england|scotland|wales|northern ireland|"
    r"remote|manchester|edinburgh|cambridge|oxford|bristol|birmingham|leeds|"
    r"glasgow|belfast|cardiff|hybrid)\b",
    re.IGNORECASE,
)


def slug_candidates(company: str) -> list[str]:
    """Generate ATS board slug candidates from a company name."""
    tokens = re.findall(r"[a-z0-9]+", (company or "").lower())
    if not tokens:
        return []

    candidates: list[str] = []
    joined = "".join(tokens)
    hyphenated = "-".join(tokens)
    for slug in (joined, hyphenated):
        if slug and slug not in candidates:
            candidates.append(slug)

    if len(tokens) >= 2 and len(tokens[0]) >= 5:
        first = tokens[0]
        if first not in candidates:
            candidates.append(first)

    return candidates


def _default_fetch_json(url: str, timeout: float = 10.0) -> Any | None:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def _location_matches_uk(location: str) -> bool:
    loc = (location or "").strip()
    if not loc:
        return True
    return bool(_UK_OR_REMOTE_RE.search(loc))


def filter_matching_roles(
    jobs: list[dict[str, str]],
    role_keywords: list[str],
    title_exclude: list[str],
) -> list[dict[str, str]]:
    """Filter normalized job dicts by role_keywords, title_exclude, and UK/Remote location."""
    kw_lower = [k.lower() for k in role_keywords if k]
    matched: list[dict[str, str]] = []
    for job in jobs:
        title = (job.get("title") or "").strip()
        if not title:
            continue
        t_lower = title.lower()
        if not any(kw in t_lower for kw in kw_lower):
            continue
        if title_excluded(title, title_exclude):
            continue
        location = (job.get("location") or "").strip()
        if not _location_matches_uk(location):
            continue
        matched.append({
            "title": title,
            "location": location,
            "url": (job.get("url") or "").strip(),
        })
    return matched


def _parse_greenhouse(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, dict):
        return []
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        return []
    out: list[dict[str, str]] = []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        loc = j.get("location")
        loc_name = loc.get("name", "") if isinstance(loc, dict) else ""
        out.append({
            "title": str(j.get("title") or ""),
            "location": str(loc_name or ""),
            "url": str(j.get("absolute_url") or ""),
        })
    return out


def _parse_lever(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, list) or not data:
        return []
    out: list[dict[str, str]] = []
    for j in data:
        if not isinstance(j, dict):
            continue
        cats = j.get("categories")
        loc_name = cats.get("location", "") if isinstance(cats, dict) else ""
        out.append({
            "title": str(j.get("text") or ""),
            "location": str(loc_name or ""),
            "url": str(j.get("hostedUrl") or ""),
        })
    return out


def _parse_ashby(data: Any) -> list[dict[str, str]]:
    if not isinstance(data, dict):
        return []
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        return []
    out: list[dict[str, str]] = []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        out.append({
            "title": str(j.get("title") or ""),
            "location": str(j.get("location") or ""),
            "url": str(j.get("jobUrl") or ""),
        })
    return out


_ATS_ENDPOINTS = (
    ("greenhouse", "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", _parse_greenhouse),
    ("lever", "https://api.lever.co/v0/postings/{slug}?mode=json", _parse_lever),
    ("lever", "https://api.eu.lever.co/v0/postings/{slug}?mode=json", _parse_lever),
    ("ashby", "https://api.ashbyhq.com/posting-api/job-board/{slug}", _parse_ashby),
)


def lookup_company_roles(
    company: str,
    *,
    role_keywords: list[str],
    title_exclude: list[str],
    ats_delay_s: float = 1.0,
    fetch_json: Callable[[str], Any | None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """Probe Greenhouse, Lever, and Ashby for open roles matching role_keywords.

    Returns (ats_info, matching_roles). ats_info is None if no board was found.
    """
    fetcher = fetch_json or _default_fetch_json
    slugs = slug_candidates(company)
    if not slugs:
        return None, []

    first_call = True
    for slug in slugs:
        for provider, url_tpl, parser in _ATS_ENDPOINTS:
            if not first_call and ats_delay_s > 0:
                sleep_fn(ats_delay_s)
            first_call = False

            url = url_tpl.format(slug=slug)
            data = fetcher(url)
            if data is None:
                continue
            jobs = parser(data)
            if not jobs:
                continue

            ats_info = {
                "provider": provider,
                "slug": slug,
                "total_jobs": len(jobs),
            }
            matching = filter_matching_roles(jobs, role_keywords, title_exclude)
            return ats_info, matching

    return None, []
