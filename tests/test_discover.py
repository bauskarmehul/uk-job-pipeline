from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from discover import run_discover
from ja.linkedin import JobCard, JobDetail, LinkedInError
from ja.store import load_seen


class FakeSponsors:
    def __init__(self, allowed: set[str]) -> None:
        self.allowed = {a.lower() for a in allowed}

    def match(self, company: str) -> list[dict[str, str]]:
        if company.strip().lower() in self.allowed:
            return [{"name": company, "town": "London", "rating": "A rating", "route": "Skilled Worker"}]
        return []


class FakeLinkedInClient:
    def __init__(self, cards: list[JobCard], details: dict[str, JobDetail | Exception]) -> None:
        self.cards = cards
        self.details = details
        self.detail_calls: list[str] = []

    def search(self, query: str, location: str, jobage_days: int, page: int) -> list[JobCard]:
        if page == 1:
            return list(self.cards)
        return []

    def detail(self, job_id: str) -> JobDetail:
        self.detail_calls.append(job_id)
        item = self.details[job_id]
        if isinstance(item, Exception):
            raise item
        return item


def _make_settings(tmp: Path) -> dict:
    ref_reg = tmp / "ref_applied.json"
    ref_reg.write_text(
        json.dumps({"applied_companies": {"Applied Corp": {}}}),
        encoding="utf-8",
    )
    return {
        "paths": {
            "data_dir": tmp / "data",
            "shortlist_dir": tmp / "shortlists",
            "ref_registry": str(ref_reg),
        },
        "search": {
            "queries": ["Solutions Engineer"],
            "locations": ["London, UK"],
            "jobage_days": 3,
            "max_pages": 2,
            "max_details_per_run": 60,
        },
        "filters": {
            "salary_floor_gbp": 45000,
            "require_external_apply": True,
            "require_uk_sponsor": True,
            "title_exclude": ["junior", "intern"],
            "hard_stop_patterns": [],
        },
    }


class TestDiscover(unittest.TestCase):
    def test_filters_and_writes_candidates_and_seen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _make_settings(tmp_path)
            sponsors = FakeSponsors({"Good Sponsor Ltd", "Easy Apply Ltd"})

            cards = [
                JobCard("1", "Junior Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/1"),
                JobCard("2", "Solutions Engineer", "Applied Corp", None, "London", "1d", "https://li/2"),
                JobCard("3", "Solutions Engineer", "No Sponsor Ltd", None, "London", "1d", "https://li/3"),
                JobCard("4", "Solutions Engineer", "Easy Apply Ltd", None, "London", "1d", "https://li/4"),
                JobCard("5", "Senior Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/5"),
            ]
            details = {
                "4": JobDetail(
                    job_id="4",
                    title="Solutions Engineer",
                    company="Easy Apply Ltd",
                    location="London",
                    description="Great role paying £70,000 - £80,000.",
                    seniority="Mid-Senior",
                    employment_type="Full-time",
                    job_function=None,
                    industries=None,
                    apply_url=None,
                    easy_apply=True,
                ),
                "5": JobDetail(
                    job_id="5",
                    title="Senior Solutions Engineer",
                    company="Good Sponsor Ltd",
                    location="London",
                    description="Great role paying £75,000 - £90,000.",
                    seniority="Mid-Senior",
                    employment_type="Full-time",
                    job_function=None,
                    industries=None,
                    apply_url="https://careers.good.example/apply/5",
                    easy_apply=False,
                ),
            }
            client = FakeLinkedInClient(cards, details)

            summary = run_discover(
                settings=settings,
                client=client,
                sponsors=sponsors,
                today=dt.date(2026, 12, 5),
            )

            self.assertEqual(summary["searched"], 5)
            self.assertEqual(summary["pre_dropped"], 3)
            self.assertEqual(summary["detailed"], 2)
            self.assertEqual(summary["kept"], 1)
            self.assertEqual(client.detail_calls, ["4", "5"])

            candidates_path = tmp_path / "data" / "candidates" / "2026-12-05.json"
            candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
            self.assertEqual(len(candidates), 1)
            self.assertEqual(candidates[0]["job_id"], "5")
            self.assertEqual(candidates[0]["salary_gbp_max"], 90000)

            seen = load_seen(tmp_path / "data")
            self.assertEqual(seen["1"]["status"], "dropped")
            self.assertIn("title", seen["1"]["reason"])
            self.assertEqual(seen["2"]["status"], "dropped")
            self.assertIn("already applied", seen["2"]["reason"])
            self.assertEqual(seen["3"]["status"], "dropped")
            self.assertIn("not on sponsor register", seen["3"]["reason"])
            self.assertEqual(seen["4"]["status"], "dropped")
            self.assertIn("no company-site apply link", seen["4"]["reason"])
            self.assertEqual(seen["5"]["status"], "kept")

            draft_path = tmp_path / "shortlists" / "2026-12-05-draft.md"
            self.assertTrue(draft_path.exists())
            draft_text = draft_path.read_text(encoding="utf-8")
            self.assertIn("Good Sponsor Ltd", draft_text)
            self.assertIn("## Dropped", draft_text)

    def test_stops_after_three_consecutive_linkedin_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _make_settings(tmp_path)
            sponsors = FakeSponsors({"Good Sponsor Ltd"})

            cards = [
                JobCard("10", "Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/10"),
                JobCard("11", "Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/11"),
                JobCard("12", "Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/12"),
                JobCard("13", "Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/13"),
            ]
            details: dict[str, JobDetail | Exception] = {
                "10": LinkedInError("429"),
                "11": LinkedInError("429"),
                "12": LinkedInError("429"),
                "13": JobDetail(
                    job_id="13",
                    title="Solutions Engineer",
                    company="Good Sponsor Ltd",
                    location="London",
                    description="£80,000",
                    seniority=None,
                    employment_type=None,
                    job_function=None,
                    industries=None,
                    apply_url="https://careers.good.example/13",
                    easy_apply=False,
                ),
            }
            client = FakeLinkedInClient(cards, details)

            summary = run_discover(
                settings=settings,
                client=client,
                sponsors=sponsors,
                today=dt.date(2026, 12, 5),
            )

            self.assertEqual(client.detail_calls, ["10", "11", "12"])
            self.assertEqual(summary["detailed"], 0)
            seen = load_seen(tmp_path / "data")
            self.assertEqual(seen, {})

    def test_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            settings = _make_settings(tmp_path)
            sponsors = FakeSponsors({"Good Sponsor Ltd"})
            cards = [
                JobCard("20", "Solutions Engineer", "Good Sponsor Ltd", None, "London", "1d", "https://li/20"),
            ]
            details = {
                "20": JobDetail(
                    job_id="20",
                    title="Solutions Engineer",
                    company="Good Sponsor Ltd",
                    location="London",
                    description="£80,000",
                    seniority=None,
                    employment_type=None,
                    job_function=None,
                    industries=None,
                    apply_url="https://careers.good.example/20",
                    easy_apply=False,
                ),
            }
            client = FakeLinkedInClient(cards, details)

            summary = run_discover(
                settings=settings,
                client=client,
                sponsors=sponsors,
                dry_run=True,
                today=dt.date(2026, 12, 5),
            )

            self.assertEqual(summary["kept"], 1)
            self.assertFalse((tmp_path / "data" / "seen.json").exists())
            self.assertFalse((tmp_path / "data" / "candidates" / "2026-12-05.json").exists())
            self.assertFalse((tmp_path / "shortlists" / "2026-12-05-draft.md").exists())


if __name__ == "__main__":
    unittest.main()
