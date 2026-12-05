from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from ja.sponsors import SponsorRegister, normalize


class TestNormalize(unittest.TestCase):
    def test_strips_punctuation_and_noise_words(self) -> None:
        self.assertEqual(normalize("Monzo Bank Limited"), "monzo bank")
        self.assertEqual(normalize("Anthropic, Inc."), "anthropic")
        self.assertEqual(normalize("Acme (UK) Holdings Plc"), "acme")
        self.assertEqual(normalize("Foo U.K. Technologies Ltd."), "foo")
        self.assertEqual(normalize("The Bar Co. International"), "bar")


class TestSponsorRegister(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cache_dir = Path(self.tmp.name)
        csv_path = self.cache_dir / "sponsors.csv"
        rows = [
            ["Organisation Name", "Town/City", "County", "Type & Rating", "Route"],
            ["Monzo Bank Limited", "London", "", "Worker (A rating)", "Skilled Worker"],
            ["Anthropic UK Ltd", "London", "", "Worker (A rating)", "Skilled Worker"],
            ["Acme Holdings Ltd t/a Globex", "London", "", "Worker (A rating)", "Skilled Worker"],
            ["ABC Corp", "Manchester", "", "Worker (A rating)", "Skilled Worker"],
            ["ABC Systems Ltd", "Manchester", "", "Worker (A rating)", "Skilled Worker"],
            ["NonSkilled Ltd", "Leeds", "", "Worker (A rating)", "Global Business Mobility"],
        ]
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows(rows)
        self.reg = SponsorRegister(self.cache_dir, max_age_days=7)
        self.reg.load()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_exact_match(self) -> None:
        res = self.reg.match("Anthropic")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["name"], "Anthropic UK Ltd")

    def test_prefix_match(self) -> None:
        res = self.reg.match("Monzo")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["name"], "Monzo Bank Limited")

    def test_trading_as_match(self) -> None:
        res = self.reg.match("Globex")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["name"], "Acme Holdings Ltd t/a Globex")

    def test_short_name_exactness(self) -> None:
        # "ABC" is < 4 chars, so it must match "ABC Corp" (exact -> "abc")
        # and NOT prefix-match "ABC Systems Ltd" ("abc systems").
        res = self.reg.match("ABC")
        self.assertEqual([r["name"] for r in res], ["ABC Corp"])

    def test_filters_out_non_skilled_worker(self) -> None:
        self.assertEqual(self.reg.match("NonSkilled"), [])


if __name__ == "__main__":
    unittest.main()
