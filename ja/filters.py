from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ja.sponsors import SponsorRegister, normalize

_DAY_RATE_RE = re.compile(
    r"^\s*(?:per\s+day|p\s*/\s*d|/day|a\s+day|pd|daily|per\s+hour|/hr|per\s+week)\b",
    re.IGNORECASE,
)

# Matches GBP salary ranges or single values:
# e.g. "£60,000 - £80,000", "£60k–£80k", "60-80k GBP", "£45,000 per annum"
_SALARY_RANGE_RE = re.compile(
    r"(?:(£)\s*)?"
    r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?"
    r"(?:\s*[-–—to]+\s*(?:(£)\s*)?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?)?"
    r"(?:\s*(GBP))?",
    re.IGNORECASE,
)


@dataclass
class Verdict:
    keep: bool
    reasons: list[str]
    salary_gbp_max: int | None


def title_excluded(title: str, excludes: list[str]) -> str | None:
    """Return the first excluded term found in title (case-insensitive), or None."""
    t_lower = title.lower()
    for term in excludes:
        if term.lower() in t_lower:
            return term
    return None


def hard_stop(description: str, patterns: list[str]) -> str | None:
    """Return the first matched hard-stop text in description, or None."""
    for pat in patterns:
        m = re.search(pat, description, re.IGNORECASE)
        if m:
            return m.group(0)
    return None


def _to_int(num_str: str, has_k: bool) -> int:
    val = float(num_str.replace(",", ""))
    if has_k:
        val *= 1000
    return int(round(val))


def parse_salary_gbp(text: str) -> tuple[int, int] | None:
    """Parse annual GBP salary (min, max) from text, ignoring day rates and non-GBP."""
    if not text:
        return None

    for m in _SALARY_RANGE_RE.finditer(text):
        pound1, num1, k1, pound2, num2, k2, gbp = m.groups()
        has_currency = bool(pound1 or pound2 or gbp)
        if not has_currency:
            continue

        # Ignore day/hour/week rates immediately following the match
        trailing = text[m.end() : m.end() + 20]
        if _DAY_RATE_RE.match(trailing):
            continue

        # If it's a range like "60-80k GBP", propagate 'k' from the upper bound
        k1_eff = bool(k1) or (bool(k2) and float(num1.replace(",", "")) < 1000)
        lo = _to_int(num1, k1_eff)
        if num2 is not None:
            hi = _to_int(num2, bool(k2))
        else:
            hi = lo

        if lo > hi:
            lo, hi = hi, lo

        # Sanity bound for annual GBP salary (avoids £500 day rates without explicit suffix)
        if hi < 10_000:
            continue

        return (lo, hi)

    return None


def _read_applied_keys(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    companies = data.get("applied_companies", {})
    if not isinstance(companies, dict):
        return set()
    return {k for name in companies if (k := normalize(name))}


def load_applied(registry_path: Path, local_registry_path: Path) -> set[str]:
    """Return union of normalized company keys from reference and local registries."""
    return _read_applied_keys(registry_path) | _read_applied_keys(local_registry_path)


def evaluate(
    job: dict,
    settings: dict,
    applied: set[str],
    sponsors: SponsorRegister | None,
) -> Verdict:
    """Evaluate a job dict against filters, returning a Verdict."""
    filters_cfg = settings.get("filters", {})
    company = (job.get("company") or "").strip()
    title = (job.get("title") or "").strip()
    description = job.get("description") or ""
    apply_url = job.get("apply_url")

    salary_range = parse_salary_gbp(description)
    salary_max = salary_range[1] if salary_range else None

    # 1. Company already applied
    comp_norm = normalize(company)
    if comp_norm and comp_norm in applied:
        return Verdict(False, [f"already applied: {company}"], salary_max)

    # 2. Title excluded
    excludes = filters_cfg.get("title_exclude", [])
    if matched_term := title_excluded(title, excludes):
        return Verdict(False, [f"title: {matched_term}"], salary_max)

    # 3. External apply required
    if filters_cfg.get("require_external_apply", False) and not (apply_url or job.get("offsite")):
        return Verdict(False, ["no company-site apply link"], salary_max)

    # 4. Hard stop in description
    patterns = filters_cfg.get("hard_stop_patterns", [])
    if matched_stop := hard_stop(description, patterns):
        return Verdict(False, [f"hard stop: {matched_stop}"], salary_max)

    # 5. Salary below floor
    floor = filters_cfg.get("salary_floor_gbp")
    if salary_max is not None and floor is not None and salary_max < floor:
        return Verdict(False, [f"salary below floor: £{salary_max}"], salary_max)

    # 6. UK sponsor check
    sponsor_matches: list[dict[str, str]] = []
    if filters_cfg.get("require_uk_sponsor", False) and sponsors is not None:
        sponsor_matches = sponsors.match(company)
        if not sponsor_matches:
            return Verdict(False, ["not on sponsor register"], salary_max)

    notes: list[str] = []
    if sponsor_matches:
        top = sponsor_matches[0]
        if top.get("match") == "fuzzy":
            notes.append(f"sponsor? VERIFY: {top['name']}, {top['town']} ({top['rating']})")
        else:
            notes.append(f"sponsor: {top['name']} ({top['rating']})")
    if salary_range:
        lo, hi = salary_range
        notes.append(f"salary: £{lo:,}–£{hi:,}")

    return Verdict(True, notes, salary_max)
