from __future__ import annotations

from dataclasses import dataclass
import html as html_mod
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_GUEST_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting"
DETAIL_VIEW_URL = "https://www.linkedin.com/jobs/view"

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_RETRY_BACKOFFS = (30, 60, 120)


class LinkedInError(Exception):
    """Raised when a LinkedIn request fails after retries or returns an error."""


@dataclass
class JobCard:
    job_id: str
    title: str
    company: str | None
    company_url: str | None
    location: str | None
    posted: str | None
    url: str


@dataclass
class JobDetail:
    job_id: str
    title: str | None
    company: str | None
    location: str | None
    description: str
    seniority: str | None
    employment_type: str | None
    job_function: str | None
    industries: str | None
    apply_url: str | None
    easy_apply: bool
    offsite: bool = False   # "Apply on company website" job (real URL is behind sign-in on guest pages)


_OFFSITE_RE = re.compile(r"apply-link-offsite|offsite-apply-icon", re.I)


def _clean(raw: str) -> str:
    stripped = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html_mod.unescape(stripped)).strip()


def _extract_div_content(html: str, class_name: str) -> str | None:
    open_re = re.compile(rf'<div[^>]*class="[^"]*{re.escape(class_name)}[^"]*"[^>]*>', re.I)
    match = open_re.search(html)
    if not match:
        return None
    start = i = match.end()
    depth = 1
    while depth > 0 and i < len(html):
        next_open = html.find("<div", i)
        next_close = html.find("</div>", i)
        if next_close == -1:
            return None
        if next_open != -1 and next_open < next_close:
            depth += 1
            i = next_open + 4
        else:
            depth -= 1
            i = next_close + 6
    return html[start : i - 6]


def extract_apply_url(html: str) -> str | None:
    """Extract and decode the external company apply URL from a job detail page."""
    code_match = re.search(r'<code[^>]*\bid=["\']applyUrl["\'][^>]*>([\s\S]*?)</code>', html, re.I)
    if not code_match:
        return None
    inner = code_match.group(1)
    comment_match = re.search(r"<!--([\s\S]*?)-->", inner)
    raw_value = comment_match.group(1) if comment_match else re.sub(r"<[^>]+>", "", inner)
    raw_url = html_mod.unescape(raw_value).strip().strip("\"'")
    if not raw_url:
        return None
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(raw_url).query)
    if "url" in qs and qs["url"] and qs["url"][0]:
        return urllib.parse.unquote(qs["url"][0]).strip().strip("\"'") or None
    return raw_url


def parse_search_html(html: str) -> list[JobCard]:
    """Parse LinkedIn guest search HTML into a list of JobCard items."""
    results: list[JobCard] = []
    for chunk in re.split(r'data-entity-urn="urn:li:jobPosting:', html)[1:]:
        id_match = re.match(r"^(\d+)", chunk)
        if not id_match:
            continue
        job_id = id_match.group(1)

        link_match = re.search(r'class="base-card__full-link[^"]*"[^>]*href="([^"]+)"', chunk, re.I)
        url = html_mod.unescape(link_match.group(1)).split("?")[0] if link_match else ""

        h3 = re.search(r'class="base-search-card__title"[^>]*>([\s\S]*?)</h3>', chunk, re.I)
        sr = re.search(r'class="sr-only"[^>]*>([\s\S]*?)</span>', chunk, re.I)
        title = _clean(h3.group(1)) if h3 else ""
        if not title and sr:
            title = _clean(sr.group(1))
        if not title:
            continue

        company, company_url = None, None
        sub = re.search(r'class="base-search-card__subtitle"[^>]*>([\s\S]*?)</h4>', chunk, re.I)
        if sub:
            a_match = re.search(r'href="([^"]+)"', sub.group(1), re.I)
            if a_match:
                company_url = html_mod.unescape(a_match.group(1)).split("?")[0]
            company = _clean(sub.group(1)) or None

        loc = re.search(r'class="job-search-card__location"[^>]*>([\s\S]*?)</span>', chunk, re.I)
        dt = re.search(r'class="job-search-card__listdate[^"]*"[^>]*datetime="([^"]+)"', chunk, re.I)
        results.append(JobCard(
            job_id=job_id,
            title=title,
            company=company,
            company_url=company_url,
            location=_clean(loc.group(1)) or None if loc else None,
            posted=dt.group(1).strip() if dt else None,
            url=url or f"{DETAIL_VIEW_URL}/{job_id}",
        ))
    return results


def parse_detail_html(html: str, job_id: str) -> JobDetail:
    """Parse a LinkedIn job detail page into a JobDetail object."""
    title_match = re.search(
        r'class="(?:top-card-layout__title|topcard__title)[^"]*"[^>]*>([\s\S]*?)</h[12]>',
        html,
        re.I,
    )
    org_match = re.search(r'<a[^>]*class="topcard__org-name-link[^"]*"[^>]*>([\s\S]*?)</a>', html, re.I)
    loc_match = re.search(r'class="topcard__flavor topcard__flavor--bullet"[^>]*>([\s\S]*?)</span>', html, re.I)

    description = ""
    desc_html = _extract_div_content(html, "show-more-less-html__markup") or _extract_div_content(
        html, "description__text"
    )
    if desc_html:
        with_breaks = re.sub(r"\s+", " ", desc_html)
        with_breaks = re.sub(r"<\s*br\s*/?>", "\n", with_breaks, flags=re.I)
        with_breaks = re.sub(r"</(?:p|li|ul|ol|div|h\d)>", "\n", with_breaks, flags=re.I)
        lines = [_clean(line) for line in with_breaks.split("\n")]
        description = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

    item_re = re.compile(
        r'class="description__job-criteria-subheader"[^>]*>([\s\S]*?)</h3>'
        r'[\s\S]*?class="description__job-criteria-text[^"]*"[^>]*>([\s\S]*?)</span>',
        re.I,
    )
    criteria = {_clean(m.group(1)).lower(): _clean(m.group(2)) for m in item_re.finditer(html)}
    apply_url = extract_apply_url(html)
    offsite = bool(apply_url) or bool(_OFFSITE_RE.search(html))

    return JobDetail(
        job_id=job_id,
        title=(_clean(title_match.group(1)) or None) if title_match else None,
        company=(_clean(org_match.group(1)) or None) if org_match else None,
        location=(_clean(loc_match.group(1)) or None) if loc_match else None,
        description=description,
        seniority=criteria.get("seniority level"),
        employment_type=criteria.get("employment type"),
        job_function=criteria.get("job function"),
        industries=criteria.get("industries"),
        apply_url=apply_url,
        easy_apply=not offsite,
        offsite=offsite,
    )


class LinkedInClient:
    """Polite, unauthenticated client for LinkedIn's public guest job endpoints."""

    def __init__(self, delay_min: float = 4.0, delay_max: float = 9.0, timeout: int = 20) -> None:
        self.delay_min = delay_min
        self.delay_max = delay_max
        self.timeout = timeout
        self._has_requested = False

    def _fetch(self, url: str) -> str:
        if self._has_requested:
            time.sleep(random.uniform(self.delay_min, self.delay_max))
        self._has_requested = True

        headers = {
            "User-Agent": _USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-GB",
        }
        for attempt in range(len(_RETRY_BACKOFFS) + 1):
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return ""
                if exc.code in (429, 999) or 500 <= exc.code < 600:
                    if attempt < len(_RETRY_BACKOFFS):
                        time.sleep(_RETRY_BACKOFFS[attempt])
                        continue
                    raise LinkedInError(f"HTTP {exc.code} after retries: {url}") from exc
                raise LinkedInError(f"HTTP {exc.code}: {url}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                raise LinkedInError(f"Request failed: {exc}") from exc
        raise LinkedInError(f"Request failed after retries: {url}")

    def search(
        self,
        query: str,
        location: str,
        jobage_days: int | None = None,
        page: int = 1,
    ) -> list[JobCard]:
        params: dict[str, str] = {}
        if query:
            params["keywords"] = query
        if location:
            params["location"] = location
        if jobage_days is not None and 0 < jobage_days < 9999:
            params["f_TPR"] = f"r{jobage_days * 86400}"
        params["start"] = str((max(page, 1) - 1) * 10)
        return parse_search_html(self._fetch(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}"))

    def detail(self, job_id: str) -> JobDetail:
        view_html = self._fetch(f"{DETAIL_VIEW_URL}/{job_id}")
        detail = (
            parse_detail_html(view_html, job_id)
            if view_html
            else JobDetail(job_id, None, None, None, "", None, None, None, None, None, True)
        )
        if not detail.description or detail.title is None:
            guest_html = self._fetch(f"{DETAIL_GUEST_URL}/{job_id}")
            if not guest_html and not view_html:
                raise LinkedInError(f"Job {job_id} not found")
            if guest_html:
                fb = parse_detail_html(guest_html, job_id)
                apply_url = detail.apply_url or fb.apply_url
                offsite = detail.offsite or fb.offsite
                return JobDetail(
                    job_id=job_id,
                    title=detail.title or fb.title,
                    company=detail.company or fb.company,
                    location=detail.location or fb.location,
                    description=detail.description or fb.description,
                    seniority=detail.seniority or fb.seniority,
                    employment_type=detail.employment_type or fb.employment_type,
                    job_function=detail.job_function or fb.job_function,
                    industries=detail.industries or fb.industries,
                    apply_url=apply_url,
                    easy_apply=not offsite,
                    offsite=offsite,
                )
        return detail
