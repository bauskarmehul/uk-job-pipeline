from __future__ import annotations

import datetime as dt
import unittest
from pathlib import Path

from ja.funding import (
    extract_amount_gbp,
    extract_company,
    extract_item,
    extract_round,
    filter_and_dedupe,
    is_uk_funding_item,
    parse_rss_xml,
    score_startup,
)

FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "uktn-funding-sample.xml"


class TestFundingExtraction(unittest.TestCase):
    def test_parse_fixture_and_html_unescape(self) -> None:
        items = parse_rss_xml(FIXTURE_PATH.read_bytes(), source="uktn")
        self.assertEqual(len(items), 8)
        nscale = items[2]
        self.assertIn("Nscale’s", nscale["title"])
        self.assertEqual(nscale["date"], "2026-10-16")

    def test_title_extraction_real_style_titles(self) -> None:
        cases = [
            (
                "Fifth Dimension raises £19.2m to scale its decision intelligence platform",
                "Fifth Dimension",
                19_200_000.0,
                None,
            ),
            (
                "Paymentology raises £129.4m to continue its global expansion",
                "Paymentology",
                129_400_000.0,
                None,
            ),
            (
                "Nscale’s rapid growth continues with £580m boost",
                None,
                580_000_000.0,
                None,  # "rapid growth" is not a growth round
            ),
            (
                "Lancaster spinout Mindgard raises £22m to scale AI security platform",
                "Mindgard",
                22_000_000.0,
                None,
            ),
            (
                "Defence investor GALLOS Technologies raises £35m Series A",
                "GALLOS Technologies",
                35_000_000.0,
                "Series A",
            ),
            (
                "First Table raises $12 million NZD in growth round",
                "First Table",
                None,  # non-USD dollar: don't misconvert
                "Growth",
            ),
            (
                "London-based Synthesia secures $12m Series A for AI video",
                "Synthesia",
                12_000_000 * 0.79,
                "Series A",
            ),
            (
                "AI startup PocketHealth lands £1.5m seed round",
                "PocketHealth",
                1_500_000.0,
                "Seed",
            ),
            (
                "Spinout scores funding to commercialise battery tech",
                None,
                None,
                None,
            ),
            (
                "Exclusive: Fintech Monzo closes €20m Series B",
                "Monzo",
                20_000_000 * 0.85,
                "Series B",
            ),
            (
                "Cambridge-based Darktrace snaps up £5m grant for cyber research",
                "Darktrace",
                5_000_000.0,
                "Grant",
            ),
        ]
        for title, exp_company, exp_amt, exp_round in cases:
            with self.subTest(title=title):
                self.assertEqual(extract_company(title), exp_company)
                self.assertEqual(extract_amount_gbp(title), exp_amt)
                self.assertEqual(extract_round(title), exp_round)

    def test_description_fallback(self) -> None:
        item = extract_item({
            "title": "Wayve announces new partnership and funding",
            "description": "London AI firm raised £50m Series C to expand.",
            "date": "2026-10-01",
            "link": "https://example.com",
            "source": "sifted",
        })
        self.assertEqual(item["company"], "Wayve")
        self.assertEqual(item["amount_gbp"], 50_000_000.0)
        self.assertEqual(item["round"], "Series C")

    def test_uk_secondary_filter(self) -> None:
        self.assertTrue(is_uk_funding_item({
            "title": "London fintech Acme raises £10m",
            "description": "",
        }))
        self.assertFalse(is_uk_funding_item({
            "title": "Berlin fintech Acme raises €10m",
            "description": "Based in Germany.",
        }))
        self.assertFalse(is_uk_funding_item({
            "title": "London tech conference opens tomorrow",
            "description": "No funding mentioned.",
        }))


class TestFilteringDedupeAndScoring(unittest.TestCase):
    def setUp(self) -> None:
        self.today = dt.date(2026, 12, 5)

    def test_filter_seed_below_threshold_date_and_excluded_rounds(self) -> None:
        raw_items = parse_rss_xml(FIXTURE_PATH.read_bytes(), source="uktn")
        extracted = [extract_item(it) for it in raw_items]
        kept = filter_and_dedupe(extracted, today=self.today)
        companies = {it["company"] for it in kept}
        # Kept: Fifth Dimension (£19.2m, Series A in desc), Paymentology (£129.4m),
        # Synthesia ($12m Series A), Wayve (€20m Series B).
        # Dropped: PocketHealth (£1.5m Seed < 3m), OldCo (>18m old), Nscale & Spinout (company=None).
        self.assertEqual(companies, {"Fifth Dimension", "Paymentology", "Synthesia", "Wayve"})

    def test_mega_round_filter(self) -> None:
        items = [
            {
                "company": "MegaCorp",
                "amount_gbp": 600_000_000.0,
                "round": "Growth",
                "date": "2026-11-01",
            },
            {
                "company": "MegaSeriesB",
                "amount_gbp": 600_000_000.0,
                "round": "Series B",
                "date": "2026-11-01",
            },
        ]
        kept = filter_and_dedupe(items, today=self.today)
        self.assertEqual([k["company"] for k in kept], ["MegaSeriesB"])

    def test_dedupe_keeps_latest_and_collects_rounds(self) -> None:
        items = [
            {
                "company": "Acme Ltd",
                "amount_gbp": 5_000_000.0,
                "round": "Seed",
                "date": "2026-01-10",
                "title": "Acme raises £5m Seed",
                "link": "https://example.com/1",
                "source": "uktn",
                "description": "",
            },
            {
                "company": "Acme",
                "amount_gbp": 15_000_000.0,
                "round": "Series A",
                "date": "2026-10-15",
                "title": "Acme raises £15m Series A",
                "link": "https://example.com/2",
                "source": "sifted",
                "description": "",
            },
        ]
        kept = filter_and_dedupe(items, today=self.today)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["date"], "2026-10-15")
        self.assertEqual(kept[0]["latest_round"], "Series A")
        self.assertEqual(kept[0]["rounds"], ["Series A", "Seed"])

    def test_scoring_rules(self) -> None:
        entry_max = {
            "sponsor": {"status": "exact"},
            "latest_round": "Series A",
            "date": "2026-11-01",  # < 6 months -> +2
            "matching_roles": [{"title": "Solutions Engineer", "location": "London", "url": "u"}],
            "ats": {"provider": "greenhouse", "slug": "acme", "total_jobs": 5},
            "title": "Acme raises £10m for AI platform",
            "description": "",
        }
        # 3 (exact) + 2 (Series A) + 2 (<6m) + 3 (matching role) + 1 (AI/platform) = 11
        self.assertEqual(score_startup(entry_max, today=self.today), 11)

        entry_mid = {
            "sponsor": {"status": "verify"},
            "latest_round": "Seed",
            "date": "2026-03-01",  # 9 months ago -> <12m -> +1
            "matching_roles": [],
            "ats": {"provider": "lever", "slug": "beta", "total_jobs": 2},
            "title": "Beta raises £4m",  # Note: "raises" must NOT trigger "ai" signal
            "description": "Retail logistics.",
        }
        # 1 (verify) + 1 (other qualifying) + 1 (<12m) + 1 (ATS no match) + 0 = 4
        self.assertEqual(score_startup(entry_mid, today=self.today), 4)


if __name__ == "__main__":
    unittest.main()
