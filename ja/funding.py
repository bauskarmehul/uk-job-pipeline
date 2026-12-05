from __future__ import annotations

import datetime as dt
import email.utils
import html
import random
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ja.sponsors import normalize

UKTN_FEED_URL = "https://www.uktech.news/funding/feed?paged={page}"
SIFTED_FEED_URL = "https://sifted.eu/feed"
TECHEU_FEED_URL = "https://tech.eu/feed/"

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_FUNDING_VERBS = (
    "raises",
    "secures",
    "lands",
    "bags",
    "closes",
    "scores",
    "nets",
    "grabs",
    "snaps up",
    "attracts",
    "receives",
    "completes",
    "announces",
    "hits",
    "picks up",
    "gets",
    "wins",
    "raised",
    "secured",
    "unveils",
)
_FUNDING_VERB_RE = re.compile(
    r"\b(" + "|".join(_FUNDING_VERBS) + r")\b",
    re.IGNORECASE,
)

_AMOUNT_RE = re.compile(
    r"([£$€])\s?(\d+(?:,\d{3})*(?:\.\d+)?)\s?(bn|billion|m|million|k)\b",
    re.IGNORECASE,
)

_ROUND_RE = re.compile(
    r"\b(pre-seed|seed|series\s+[a-e]|growth(?=\s+(?:round|funding|equity|investment))|debt|grant)\b",
    re.IGNORECASE,
)

_UK_MENTION_RE = re.compile(
    r"\b(uk|u\.k\.|united kingdom|london|british|britain|england|scotland|wales|"
    r"northern ireland|manchester|edinburgh|cambridge|oxford|bristol|birmingham|"
    r"leeds|glasgow|belfast|cardiff|sheffield|newcastle|reading|brighton)\b",
    re.IGNORECASE,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")

_LEADING_LOC_BASED_RE = re.compile(
    r"^(?:[A-Za-z][A-Za-z\s.-]{1,25}-based)\s+",
    re.IGNORECASE,
)

_DESCRIPTOR_WORDS = frozenset({
    "uk", "u.k.", "british", "london", "scottish", "welsh", "english",
    "ai", "fintech", "healthtech", "biotech", "deeptech", "cleantech",
    "climatetech", "insurtech", "proptech", "regtech", "edtech", "medtech",
    "cybersecurity", "cyber", "saas", "software", "tech", "technology",
    "startup", "start-up", "scaleup", "scale-up", "spinout", "spin-out",
    "company", "firm", "platform", "developer", "maker", "provider",
    "digital", "enterprise", "b2b", "consumer", "exclusive",
})

_NON_NAME_EXACT = _DESCRIPTOR_WORDS | frozenset({
    "report", "investors", "funding", "vc", "vcs", "founders", "founder",
    "this", "these", "those", "it", "they", "we", "you", "new",
})

_NON_NAME_PREFIX_RE = re.compile(
    r"^(?:how|why|what|when|where|who|the\s+uk|a\s+|an\s+|this\s+|these\s+|new\s+|exclusive\b)",
    re.IGNORECASE,
)

_AI_SAAS_SIGNAL_RE = re.compile(
    r"\b(ai|machine learning|data|platform|saas|api|automation|agent)\b",
    re.IGNORECASE,
)

_SERIES_AC = frozenset({"series a", "series b", "series c"})


def subtract_months(ref_date: dt.date, months: int) -> dt.date:
    """Return ref_date minus `months` calendar months, clamping day to month end."""
    year = ref_date.year
    month = ref_date.month - months
    while month <= 0:
        month += 12
        year -= 1
    # Clamp day to valid range for target month
    for day in range(ref_date.day, 27, -1):
        try:
            return dt.date(year, month, day)
        except ValueError:
            continue
    return dt.date(year, month, 1)


def _strip_html(text: str) -> str:
    unescaped = html.unescape(text or "")
    cleaned = _HTML_TAG_RE.sub(" ", unescaped)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_pubdate(pub_date: str) -> dt.date | None:
    """Parse an RSS pubDate string into a date."""
    if not pub_date or not pub_date.strip():
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(pub_date.strip())
        return parsed.date()
    except (TypeError, ValueError):
        return None


def parse_rss_xml(xml_bytes: bytes, source: str) -> list[dict[str, Any]]:
    """Parse RSS XML bytes into raw item dicts."""
    root = ET.fromstring(xml_bytes)
    items: list[dict[str, Any]] = []
    for item_el in root.findall(".//item"):
        raw_title = item_el.findtext("title") or ""
        title = html.unescape(raw_title).strip()
        link = (item_el.findtext("link") or "").strip()
        raw_desc = item_el.findtext("description") or ""
        description = _strip_html(raw_desc)
        pub_raw = item_el.findtext("pubDate") or ""
        pub_date = parse_pubdate(pub_raw)
        items.append({
            "title": title,
            "link": link,
            "description": description,
            "date": pub_date.isoformat() if pub_date else None,
            "source": source,
        })
    return items


def _clean_company_candidate(subject: str) -> str | None:
    s = subject.strip(" \t\r\n-:;\"'“”‘’")
    if not s:
        return None

    # Strip leading descriptors ending in a colon or comma (e.g. "Exclusive: X", "Backed by Y, X")
    for sep in (":", ","):
        if sep in s:
            after = s.rsplit(sep, 1)[1].strip(" \t\r\n-:;\"'“”‘’")
            if after:
                s = after

    # Strip "<Place>-based" prefix
    while True:
        m = _LEADING_LOC_BASED_RE.match(s)
        if not m:
            break
        rest = s[m.end():].strip()
        if not rest:
            break
        s = rest

    # Headlines put descriptors before the name: "Lancaster spinout Mindgard",
    # "Defence investor GALLOS Technologies", "M&A advisory LAVA". Keep only the
    # tokens after the LAST descriptor/lowercase token. Connectors (of, and, &, for)
    # between capitalised tokens don't count as breaks ("Bank of X").
    tokens = s.split()
    connectors = {"of", "and", "&", "for", "the", "de", "la"}
    last_break = -1
    for i, tok in enumerate(tokens[:-1]):
        tok_clean = tok.lower().strip(",.:;\"'“”‘’")
        is_connector = (
            tok_clean in connectors and 0 < i < len(tokens) - 1
            and tokens[i - 1][:1].isupper() and tokens[i + 1][:1].isupper()
        )
        if is_connector:
            continue
        if tok_clean in _DESCRIPTOR_WORDS or tok[:1].islower():
            last_break = i
    tokens = tokens[last_break + 1:]
    s = " ".join(tokens).strip(" \t\r\n-:;\"'“”‘’")

    if not s:
        return None
    if len(s) > 60 or len(s.split()) > 6:
        return None
    if s.lower() in _NON_NAME_EXACT:
        return None
    if _NON_NAME_PREFIX_RE.match(s):
        return None
    # Must start with an uppercase letter or digit to look like a proper name
    if not (s[0].isupper() or s[0].isdigit()):
        return None
    return s


def extract_company(title: str, description: str = "") -> str | None:
    """Extract company name before a funding verb (title first, description fallback)."""
    for text in (title, description):
        if not text:
            continue
        m = _FUNDING_VERB_RE.search(text)
        if m:
            subject = text[:m.start()]
            company = _clean_company_candidate(subject)
            if company:
                return company
    return None


def extract_amount_gbp(
    title: str,
    description: str = "",
    usd_gbp: float = 0.79,
    eur_gbp: float = 0.85,
) -> float | None:
    """Extract first money expression and convert to GBP float."""
    for text in (title, description):
        if not text:
            continue
        m = _AMOUNT_RE.search(text)
        if m:
            # "$12 million NZD" etc.: other dollar currencies, skip rather than misconvert
            if re.match(r"\s*(NZD|AUD|CAD|SGD|HKD)\b", text[m.end():], re.IGNORECASE):
                return None
            currency, num_str, unit = m.group(1), m.group(2), m.group(3).lower()
            val = float(num_str.replace(",", ""))
            if unit in ("bn", "billion"):
                val *= 1_000_000_000
            elif unit in ("m", "million"):
                val *= 1_000_000
            elif unit == "k":
                val *= 1_000
            if currency == "$":
                val *= usd_gbp
            elif currency == "€":
                val *= eur_gbp
            return round(val, 2)
    return None


def extract_round(title: str, description: str = "") -> str | None:
    """Extract funding round label (title first, description fallback)."""
    for text in (title, description):
        if not text:
            continue
        m = _ROUND_RE.search(text)
        if m:
            raw = re.sub(r"\s+", " ", m.group(1).strip().lower())
            if raw.startswith("series "):
                return "Series " + raw.split()[1].upper()
            if raw == "pre-seed":
                return "Pre-seed"
            return raw.capitalize()
    return None


def extract_item(
    raw_item: dict[str, Any],
    usd_gbp: float = 0.79,
    eur_gbp: float = 0.85,
) -> dict[str, Any]:
    """Extract structured funding fields from a parsed RSS item."""
    title = raw_item.get("title") or ""
    description = raw_item.get("description") or ""
    return {
        "company": extract_company(title, description),
        "amount_gbp": extract_amount_gbp(title, description, usd_gbp=usd_gbp, eur_gbp=eur_gbp),
        "round": extract_round(title, description),
        "date": raw_item.get("date"),
        "title": title,
        "link": raw_item.get("link") or "",
        "source": raw_item.get("source") or "",
        "description": description,
    }


def is_uk_funding_item(raw_item: dict[str, Any]) -> bool:
    """For secondary feeds: require UK mention and a funding pattern."""
    combined = f"{raw_item.get('title', '')} {raw_item.get('description', '')}"
    if not _UK_MENTION_RE.search(combined):
        return False
    has_funding = bool(
        _FUNDING_VERB_RE.search(combined)
        or _AMOUNT_RE.search(combined)
        or _ROUND_RE.search(combined)
    )
    return has_funding


def _fetch_or_cache_xml(
    url: str,
    cache_path: Path,
    cache_hours: float,
    delay_min_s: float,
    delay_max_s: float,
    offline: bool,
    fetched_any_network: list[bool],
) -> bytes | None:
    if cache_path.exists():
        age_s = time.time() - cache_path.stat().st_mtime
        if offline or age_s < cache_hours * 3600:
            return cache_path.read_bytes()

    if offline:
        return None

    if fetched_any_network[0] and delay_max_s > 0:
        time.sleep(random.uniform(delay_min_s, delay_max_s))

    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        fetched_any_network[0] = True
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(data)
        return data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"Warning: failed to fetch {url}: {exc}", flush=True)
        return None


def fetch_funding_items(
    cache_dir: Path,
    *,
    max_pages: int = 40,
    max_age_months: int = 18,
    cache_hours: float = 24.0,
    delay_min_s: float = 2.0,
    delay_max_s: float = 4.0,
    offline: bool = False,
    today: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Fetch RSS items from UKTN (paged) and Sifted/Tech.eu (page 1), with caching."""
    ref_date = today or dt.date.today()
    cutoff_date = subtract_months(ref_date, max_age_months)
    funding_cache = Path(cache_dir) / "funding"
    fetched_any = [False]
    all_items: list[dict[str, Any]] = []

    # Primary: UKTN paged
    for page in range(1, max_pages + 1):
        url = UKTN_FEED_URL.format(page=page)
        cpath = funding_cache / f"uktn-p{page}.xml"
        xml_bytes = _fetch_or_cache_xml(
            url, cpath, cache_hours, delay_min_s, delay_max_s, offline, fetched_any
        )
        if not xml_bytes:
            break
        try:
            page_items = parse_rss_xml(xml_bytes, source="uktn")
        except ET.ParseError as exc:
            print(f"Warning: failed to parse {cpath}: {exc}", flush=True)
            continue
        if not page_items:
            break
        all_items.extend(page_items)

        dates = [
            dt.date.fromisoformat(it["date"])
            for it in page_items
            if it.get("date")
        ]
        if dates and min(dates) < cutoff_date:
            break

    # Secondary: Sifted and Tech.eu (latest page only)
    for source_name, url in (("sifted", SIFTED_FEED_URL), ("techeu", TECHEU_FEED_URL)):
        cpath = funding_cache / f"{source_name}-p1.xml"
        xml_bytes = _fetch_or_cache_xml(
            url, cpath, cache_hours, delay_min_s, delay_max_s, offline, fetched_any
        )
        if not xml_bytes:
            continue
        try:
            sec_items = parse_rss_xml(xml_bytes, source=source_name)
        except ET.ParseError as exc:
            print(f"Warning: failed to parse {cpath}: {exc}", flush=True)
            continue
        all_items.extend(it for it in sec_items if is_uk_funding_item(it))

    return all_items


def filter_and_dedupe(
    items: list[dict[str, Any]],
    *,
    max_age_months: int = 18,
    min_amount_gbp: float = 3_000_000,
    max_amount_gbp: float = 500_000_000,
    exclude_rounds: list[str] | None = None,
    today: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Filter parsed items by age, round, and amount, then dedupe by normalized company."""
    ref_date = today or dt.date.today()
    cutoff_date = subtract_months(ref_date, max_age_months)
    excluded = {r.strip().lower() for r in (exclude_rounds if exclude_rounds is not None else ["grant", "debt"])}

    qualifying: list[dict[str, Any]] = []
    for item in items:
        company = item.get("company")
        if not company:
            continue

        date_str = item.get("date")
        if date_str:
            item_date = dt.date.fromisoformat(date_str)
            if item_date < cutoff_date:
                continue

        round_str = item.get("round")
        round_lower = round_str.lower() if round_str else ""
        if round_lower in excluded:
            continue

        amount = item.get("amount_gbp")
        is_series_ac = round_lower in _SERIES_AC

        if not is_series_ac and (amount is None or amount < min_amount_gbp):
            continue

        if amount is not None and amount > max_amount_gbp and not is_series_ac:
            continue

        qualifying.append(item)

    # Dedupe by normalized company name, keeping most recent item and collecting all rounds
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in qualifying:
        key = normalize(item["company"]) or item["company"].lower()
        grouped.setdefault(key, []).append(item)

    deduped: list[dict[str, Any]] = []
    for group in grouped.values():
        group.sort(key=lambda x: x.get("date") or "", reverse=True)
        latest = dict(group[0])
        rounds: list[str] = []
        for entry in group:
            r = entry.get("round")
            if r and r not in rounds:
                rounds.append(r)
        latest["rounds"] = rounds
        latest["latest_round"] = latest.get("round")
        deduped.append(latest)

    return deduped


def score_startup(
    entry: dict[str, Any],
    *,
    today: dt.date | None = None,
) -> int:
    """Score a funded startup entry (integer points).

    Scoring rules:
    - Sponsor status: exact +3, verify (fuzzy) +1, none +0
    - Round: Series A/B/C +2, other qualifying +1
    - Funding age: < 6 months +2, < 12 months +1, >= 12 months +0
    - ATS / open roles: >= 1 matching open role +3, ATS found with 0 matching roles +1
    - AI/data/SaaS signal in title/description: +1
    """
    score = 0
    ref_date = today or dt.date.today()

    sponsor = entry.get("sponsor") or {}
    status = sponsor.get("status")
    if status == "exact":
        score += 3
    elif status == "verify":
        score += 1

    latest_round = (entry.get("latest_round") or entry.get("round") or "").lower()
    if latest_round in _SERIES_AC:
        score += 2
    else:
        score += 1

    date_str = entry.get("date")
    if date_str:
        item_date = dt.date.fromisoformat(date_str)
        if item_date > subtract_months(ref_date, 6):
            score += 2
        elif item_date > subtract_months(ref_date, 12):
            score += 1

    matching_roles = entry.get("matching_roles") or []
    if len(matching_roles) >= 1:
        score += 3
    elif entry.get("ats") is not None:
        score += 1

    text = f"{entry.get('title', '')} {entry.get('description', '')}"
    if _AI_SAAS_SIGNAL_RE.search(text):
        score += 1

    return score
