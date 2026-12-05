from __future__ import annotations

import unittest

from ja.ats import filter_matching_roles, lookup_company_roles, slug_candidates


class TestAtsSlugsAndMatching(unittest.TestCase):
    def test_slug_candidates(self) -> None:
        self.assertEqual(
            slug_candidates("Fifth Dimension"),
            ["fifthdimension", "fifth-dimension", "fifth"],
        )
        # First token < 5 chars -> no first-token fallback
        self.assertEqual(
            slug_candidates("Oak Bank"),
            ["oakbank", "oak-bank"],
        )
        # Single token -> deduplicated
        self.assertEqual(slug_candidates("Paymentology"), ["paymentology"])

    def test_filter_matching_roles(self) -> None:
        jobs = [
            {"title": "Senior Solutions Engineer", "location": "London, UK", "url": "https://a/1"},
            {"title": "Junior Solutions Engineer", "location": "London, UK", "url": "https://a/2"},
            {"title": "Solutions Architect", "location": "San Francisco, US", "url": "https://a/3"},
            {"title": "AI Engineer", "location": "Remote", "url": "https://a/4"},
            {"title": "Product Manager", "location": "", "url": "https://a/5"},
            {"title": "Account Executive", "location": "London", "url": "https://a/6"},
        ]
        matched = filter_matching_roles(
            jobs,
            role_keywords=["solutions engineer", "solutions architect", "ai engineer", "product manager"],
            title_exclude=["junior", "account executive"],
        )
        self.assertEqual(
            [m["title"] for m in matched],
            ["Senior Solutions Engineer", "AI Engineer", "Product Manager"],
        )

    def test_lookup_company_roles_greenhouse_mock(self) -> None:
        def fake_fetch(url: str):
            if url == "https://boards-api.greenhouse.io/v1/boards/fifthdimension/jobs":
                return {
                    "jobs": [
                        {
                            "title": "Solutions Consultant",
                            "location": {"name": "London, United Kingdom"},
                            "absolute_url": "https://boards.greenhouse.io/fifthdimension/jobs/1",
                        },
                        {
                            "title": "Finance Director",
                            "location": {"name": "London"},
                            "absolute_url": "https://boards.greenhouse.io/fifthdimension/jobs/2",
                        },
                    ]
                }
            return None

        ats, roles = lookup_company_roles(
            "Fifth Dimension",
            role_keywords=["solutions consultant"],
            title_exclude=["director"],
            ats_delay_s=0.0,
            fetch_json=fake_fetch,
        )
        self.assertEqual(ats, {"provider": "greenhouse", "slug": "fifthdimension", "total_jobs": 2})
        self.assertEqual(len(roles), 1)
        self.assertEqual(roles[0]["title"], "Solutions Consultant")

    def test_lookup_company_roles_lever_eu_and_ashby_mock(self) -> None:
        def fake_fetch_lever(url: str):
            if url == "https://api.eu.lever.co/v0/postings/acme?mode=json":
                return [
                    {
                        "text": "Forward Deployed Engineer",
                        "categories": {"location": "London"},
                        "hostedUrl": "https://jobs.eu.lever.co/acme/123",
                    }
                ]
            return None

        ats, roles = lookup_company_roles(
            "Acme",
            role_keywords=["forward deployed"],
            title_exclude=[],
            ats_delay_s=0.0,
            fetch_json=fake_fetch_lever,
        )
        self.assertEqual(ats, {"provider": "lever", "slug": "acme", "total_jobs": 1})
        self.assertEqual(roles[0]["url"], "https://jobs.eu.lever.co/acme/123")

        def fake_fetch_ashby(url: str):
            if url == "https://api.ashbyhq.com/posting-api/job-board/beta":
                return {
                    "jobs": [
                        {
                            "title": "Technical Product Manager",
                            "location": "Remote - UK",
                            "jobUrl": "https://jobs.ashbyhq.com/beta/456",
                        }
                    ]
                }
            return None

        ats2, roles2 = lookup_company_roles(
            "Beta",
            role_keywords=["product manager"],
            title_exclude=[],
            ats_delay_s=0.0,
            fetch_json=fake_fetch_ashby,
        )
        self.assertEqual(ats2, {"provider": "ashby", "slug": "beta", "total_jobs": 1})
        self.assertEqual(roles2[0]["title"], "Technical Product Manager")

    def test_lookup_returns_none_when_all_404(self) -> None:
        ats, roles = lookup_company_roles(
            "NoBoardCo",
            role_keywords=["solutions engineer"],
            title_exclude=[],
            ats_delay_s=0.0,
            fetch_json=lambda _url: None,
        )
        self.assertIsNone(ats)
        self.assertEqual(roles, [])


if __name__ == "__main__":
    unittest.main()
