from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from ja.config import load_settings
from ja.filters import evaluate, hard_stop, load_applied, parse_salary_gbp
from ja.sponsors import SponsorRegister


class TestSalaryParsing(unittest.TestCase):
    def test_standard_and_k_ranges(self) -> None:
        self.assertEqual(parse_salary_gbp("Salary: £60,000 - £80,000"), (60000, 80000))
        self.assertEqual(parse_salary_gbp("£60k–£80k"), (60000, 80000))
        self.assertEqual(parse_salary_gbp("60-80k GBP"), (60000, 80000))
        self.assertEqual(parse_salary_gbp("£45,000 per annum"), (45000, 45000))

    def test_ignores_day_rates_and_non_gbp(self) -> None:
        self.assertIsNone(parse_salary_gbp("£500 per day"))
        self.assertIsNone(parse_salary_gbp("£500 p/d"))
        self.assertIsNone(parse_salary_gbp("$120,000 - $150,000"))
        self.assertIsNone(parse_salary_gbp("€70,000 - €90,000"))


class TestHardStopWithRealSettings(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = load_settings()
        self.patterns = self.settings["filters"]["hard_stop_patterns"]

    def test_hits(self) -> None:
        self.assertIsNotNone(hard_stop("Candidates must hold SC clearance.", self.patterns))
        self.assertIsNotNone(
            hard_stop("Unfortunately we are unable to offer visa sponsorship.", self.patterns)
        )

    def test_non_hit(self) -> None:
        self.assertIsNone(
            hard_stop("We offer visa sponsorship for this role.", self.patterns)
        )


class TestEvaluate(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = load_settings()
        self.tmp = tempfile.TemporaryDirectory()
        cache_dir = Path(self.tmp.name)
        with (cache_dir / "sponsors.csv").open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([
                ["Organisation Name", "Town/City", "County", "Type & Rating", "Route"],
                ["Monzo Bank Limited", "London", "", "Worker (A rating)", "Skilled Worker"],
            ])
        self.sponsors = SponsorRegister(cache_dir)
        self.sponsors.load()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _base_job(self) -> dict:
        return {
            "title": "Solutions Engineer",
            "company": "Monzo",
            "description": "Great role. Salary £60,000 - £80,000.",
            "apply_url": "https://monzo.com/careers/123",
        }

    def test_keep_with_notes(self) -> None:
        v = evaluate(self._base_job(), self.settings, set(), self.sponsors)
        self.assertTrue(v.keep)
        self.assertEqual(v.salary_gbp_max, 80000)
        # "Monzo" -> "Monzo Bank Limited" is a prefix (fuzzy) match, so it is flagged for verification
        self.assertTrue(any("sponsor? VERIFY: Monzo Bank Limited" in r for r in v.reasons))
        self.assertTrue(any("salary: £60,000–£80,000" in r for r in v.reasons))

    def test_drop_already_applied(self) -> None:
        v = evaluate(self._base_job(), self.settings, {"monzo"}, self.sponsors)
        self.assertFalse(v.keep)
        self.assertEqual(v.reasons, ["already applied: Monzo"])

    def test_drop_title_excluded(self) -> None:
        job = self._base_job()
        job["title"] = "Junior Solutions Engineer"
        v = evaluate(job, self.settings, set(), self.sponsors)
        self.assertFalse(v.keep)
        self.assertEqual(v.reasons, ["title: junior"])

    def test_drop_no_external_apply(self) -> None:
        job = self._base_job()
        job["apply_url"] = ""
        v = evaluate(job, self.settings, set(), self.sponsors)
        self.assertFalse(v.keep)
        self.assertEqual(v.reasons, ["no company-site apply link"])

    def test_drop_hard_stop(self) -> None:
        job = self._base_job()
        job["description"] = "Must hold SC clearance."
        v = evaluate(job, self.settings, set(), self.sponsors)
        self.assertFalse(v.keep)
        self.assertTrue(v.reasons[0].startswith("hard stop: "))

    def test_drop_salary_below_floor(self) -> None:
        job = self._base_job()
        job["description"] = "Salary £35,000 - £40,000"
        v = evaluate(job, self.settings, set(), self.sponsors)
        self.assertFalse(v.keep)
        self.assertEqual(v.reasons, ["salary below floor: £40000"])

    def test_drop_not_on_sponsor_register(self) -> None:
        job = self._base_job()
        job["company"] = "UnknownStartup"
        v = evaluate(job, self.settings, set(), self.sponsors)
        self.assertFalse(v.keep)
        self.assertEqual(v.reasons, ["not on sponsor register"])

    def test_load_applied_union(self) -> None:
        p1 = Path(self.tmp.name) / "ref.json"
        p2 = Path(self.tmp.name) / "local.json"
        p1.write_text(json.dumps({"applied_companies": {"Monzo Ltd": {}}}), encoding="utf-8")
        res = load_applied(p1, p2)
        self.assertEqual(res, {"monzo"})


if __name__ == "__main__":
    unittest.main()
