from __future__ import annotations

import csv
import re
import time
import urllib.request
from pathlib import Path

GOV_UK_SPONSORS_URL = (
    "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
)
CSV_LINK_RE = re.compile(
    r'https://assets\.publishing\.service\.gov\.uk/media/[^"\']+\.csv'
)
TA_SPLIT_RE = re.compile(r"\b(?:t/a|trading\s+as)\b", re.IGNORECASE)

NOISE_WORDS = frozenset({
    "ltd", "limited", "plc", "llp", "inc", "uk", "group", "holdings",
    "technologies", "technology", "the", "co", "company", "corp",
    "corporation", "international", "services",
})


def normalize(name: str) -> str:
    """Normalize a company name for sponsor-register matching."""
    s = name.lower()
    s = re.sub(r"\bt/a\b", " ", s)
    s = re.sub(r"[.'’]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    tokens = [t for t in s.split() if t not in NOISE_WORDS]
    return " ".join(tokens)


class SponsorRegister:
    """Home Office Register of Licensed Sponsors (Skilled Worker)."""

    def __init__(self, cache_dir: Path, max_age_days: int = 7) -> None:
        self.cache_dir = Path(cache_dir)
        self.max_age_days = max_age_days
        self.csv_path = self.cache_dir / "sponsors.csv"
        self._exact: dict[str, list[dict[str, str]]] = {}
        self._ta_exact: dict[str, list[dict[str, str]]] = {}
        self._by_first_token: dict[str, list[str]] = {}

    def _is_stale(self) -> bool:
        if not self.csv_path.exists():
            return True
        age_seconds = time.time() - self.csv_path.stat().st_mtime
        return age_seconds > self.max_age_days * 86400

    def _download_csv(self) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            GOV_UK_SPONSORS_URL, headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        matches = CSV_LINK_RE.findall(html)
        if not matches:
            raise RuntimeError("Could not find sponsor register CSV link on GOV.UK")
        csv_req = urllib.request.Request(
            matches[0], headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(csv_req, timeout=60) as resp:
            data = resp.read()
        self.csv_path.write_bytes(data)

    def load(self) -> None:
        """Ensure cached CSV is fresh, parse Skilled Worker rows, and build index."""
        if self._is_stale():
            self._download_csv()

        self._exact.clear()
        self._ta_exact.clear()
        self._by_first_token.clear()

        with self.csv_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                route = (row.get("Route") or "").strip()
                if "Skilled Worker" not in route:
                    continue
                name = (row.get("Organisation Name") or "").strip()
                if not name:
                    continue
                entry = {
                    "name": name,
                    "town": (row.get("Town/City") or "").strip(),
                    "rating": (row.get("Type & Rating") or "").strip(),
                    "route": route,
                }
                norm = normalize(name)
                if norm:
                    if norm not in self._exact:
                        self._exact[norm] = []
                        first_tok = norm.split()[0]
                        self._by_first_token.setdefault(first_tok, []).append(norm)
                    self._exact[norm].append(entry)

                ta_parts = TA_SPLIT_RE.split(name, maxsplit=1)
                if len(ta_parts) == 2:
                    ta_norm = normalize(ta_parts[1])
                    if ta_norm:
                        self._ta_exact.setdefault(ta_norm, []).append(entry)

    aliases: dict[str, str] = {}   # normalized LinkedIn name -> register name to try instead

    def match(self, company: str) -> list[dict[str, str]]:
        """Return matching sponsor rows, best first. Each row has "match": "exact" | "fuzzy"."""
        company = re.sub(r"\([^)]*\)", " ", company)   # "Amazon Web Services (AWS)" -> "Amazon Web Services"
        comp_norm = normalize(company)
        if comp_norm in self.aliases:
            comp_norm = normalize(self.aliases[comp_norm])
        if not comp_norm:
            return []

        results: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()

        def _add(entries: list[dict[str, str]], kind: str) -> None:
            for e in entries:
                key = (e["name"], e["town"], e["route"])
                if key not in seen:
                    seen.add(key)
                    results.append({**e, "match": kind})

        # 1. Exact normalized equality
        if comp_norm in self._exact:
            _add(self._exact[comp_norm], "exact")

        # 2. Trading-as (t/a) exact normalized equality
        if comp_norm in self._ta_exact:
            _add(self._ta_exact[comp_norm], "exact")

        # 3. Prefix match (skip for short names < 4 chars) -- fuzzy, must be verified by a human/Claude
        if len(comp_norm) >= 4:
            prefix = comp_norm + " "
            first_tok = comp_norm.split()[0]
            for reg_norm in self._by_first_token.get(first_tok, ()):
                if reg_norm.startswith(prefix):
                    _add(self._exact[reg_norm], "fuzzy")

        return results
