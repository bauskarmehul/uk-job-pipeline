"""Fetch job descriptions from Lever / Ashby / Greenhouse public APIs into applications/<date>_<Company>/jd.md.

Usage: python fetch_jd.py <date> <Company> <job_url> [<Company> <job_url> ...]
"""
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def strip(h):
    h = html.unescape(h or "")
    h = re.sub(r"<\s*(br|/p|/li|/h\d)\s*/?>", "\n", h, flags=re.I)
    h = re.sub(r"<li[^>]*>", "- ", h, flags=re.I)
    h = re.sub(r"<[^>]+>", "", h)
    return re.sub(r"\n{3,}", "\n\n", h).strip()


def fetch(url):
    m = re.search(r"jobs\.lever\.co/([^/]+)/([0-9a-f-]+)", url)
    if m:
        slug, jid = m.groups()
        for host in ("api.lever.co", "api.eu.lever.co"):
            try:
                j = get(f"https://{host}/v0/postings/{slug}/{jid}")
                parts = [j.get("descriptionPlain", "")]
                for lst in j.get("lists", []):
                    parts.append(f"\n## {lst.get('text')}\n" + strip(lst.get("content")))
                parts.append(j.get("additionalPlain", ""))
                return j["text"], j.get("categories", {}).get("location", ""), "\n".join(parts)
            except Exception:
                continue
    m = re.search(r"jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]+)", url)
    if m:
        slug, jid = m.groups()
        board = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
        for j in board.get("jobs", []):
            if j.get("id") == jid or jid in (j.get("jobUrl") or ""):
                comp = j.get("compensation", {}) or {}
                comp_s = comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or ""
                body = j.get("descriptionPlain") or strip(j.get("descriptionHtml"))
                return j["title"], j.get("location", ""), (f"**Compensation:** {comp_s}\n\n" if comp_s else "") + body
    m = re.search(r"greenhouse\.io/([^/]+)/jobs/(\d+)", url)
    if m:
        slug, jid = m.groups()
        for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
            try:
                j = get(f"https://{host}/v1/boards/{slug}/jobs/{jid}")
                return j["title"], (j.get("location") or {}).get("name", ""), strip(j.get("content"))
            except Exception:
                continue
    raise RuntimeError(f"could not fetch {url}")


def main():
    date, args = sys.argv[1], sys.argv[2:]
    for company, url in zip(args[::2], args[1::2]):
        try:
            title, loc, body = fetch(url)
        except Exception as e:
            print(f"FAIL {company}: {e}")
            continue
        d = Path("applications") / f"{date}_{company}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "jd.md").write_text(
            f"# {title} - {company}\n\n- **Title:** {title}\n- **Company:** {company}\n- **Location:** {loc}\n- **Apply URL:** {url}\n\n## Description\n\n{body}\n",
            encoding="utf-8",
        )
        print(f"ok {company}: {title} | {loc} | {len(body)} chars")


if __name__ == "__main__":
    main()
