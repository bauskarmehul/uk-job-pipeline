from __future__ import annotations

import json
from pathlib import Path
import unittest

from ja.linkedin import (
    JobCard,
    JobDetail,
    extract_apply_url,
    parse_detail_html,
    parse_search_html,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestParseSearchHtml(unittest.TestCase):
    def test_parse_search_cards_fixture(self) -> None:
        raw_html = json.loads((FIXTURES_DIR / "search-cards.json").read_text("utf-8"))
        cards = parse_search_html(raw_html)
        self.assertEqual(len(cards), 2)

        first = cards[0]
        self.assertIsInstance(first, JobCard)
        self.assertEqual(first.job_id, "4425498329")
        self.assertEqual(first.title, "Artificial Intelligence Engineer")
        self.assertEqual(first.company, "Humans.tech")
        self.assertEqual(first.company_url, "https://it.linkedin.com/company/wearehumanstech")
        self.assertEqual(first.location, "Italy")
        self.assertEqual(first.posted, "2026-07-10")
        self.assertEqual(
            first.url,
            "https://it.linkedin.com/jobs/view/artificial-intelligence-engineer-at-humans-tech-4425498329",
        )

        second = cards[1]
        self.assertEqual(second.job_id, "4425494976")
        self.assertEqual(second.title, "Machine Learning Engineer")

    def test_entities_and_whitespace_collapsed(self) -> None:
        snippet = """
        <div data-entity-urn="urn:li:jobPosting:1234567890">
          <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/1234567890?trk=abc">
            <span class="sr-only">  Senior   R&amp;D   Engineer  </span>
          </a>
          <h4 class="base-search-card__subtitle">
            <a href="https://www.linkedin.com/company/acme?trk=x"> Acme &amp; Co&nbsp;Ltd </a>
          </h4>
          <span class="job-search-card__location">  London,   UK </span>
        </div>
        """
        cards = parse_search_html(snippet)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].title, "Senior R&D Engineer")
        self.assertEqual(cards[0].company, "Acme & Co Ltd")
        self.assertEqual(cards[0].location, "London, UK")
        self.assertEqual(cards[0].url, "https://www.linkedin.com/jobs/view/1234567890")


class TestParseDetailHtml(unittest.TestCase):
    def test_parse_detail_orbis_fixture(self) -> None:
        html = (FIXTURES_DIR / "detail-orbis-excerpt.html").read_text("utf-8")
        detail = parse_detail_html(html, "4400112233")
        self.assertIsInstance(detail, JobDetail)
        self.assertEqual(detail.job_id, "4400112233")
        self.assertEqual(detail.title, "Agentic AI Engineer - Full remote - Europe")
        self.assertEqual(detail.seniority, "Mid-Senior level")
        self.assertEqual(detail.employment_type, "Contract")
        self.assertEqual(detail.job_function, "Information Technology")
        self.assertEqual(detail.industries, "Technology, Information and Media")
        self.assertIsNone(detail.apply_url)
        self.assertTrue(detail.easy_apply)
        self.assertIn("What you’ll be doing:", detail.description)
        self.assertIn(
            "Designing and building agentic & multi-agent systems\n"
            "Developing high-performance APIs that power AI agents at scale",
            detail.description,
        )

    def test_external_apply_wrapper_fixture(self) -> None:
        html = """
        <html>
          <body>
            <h1 class="top-card-layout__title">Solutions Engineer</h1>
            <a class="topcard__org-name-link" href="https://www.linkedin.com/company/acme">Acme Corp</a>
            <span class="topcard__flavor topcard__flavor--bullet">London, United Kingdom</span>
            <div class="show-more-less-html__markup">
              <p>Join our team.</p><ul><li>Build demos</li><li>Work with customers</li></ul>
            </div>
            <code id="applyUrl" style="display: none"><!--"https://www.linkedin.com/jobs/view/externalApply/987654321?url=https%3A%2F%2Fboards.greenhouse.io%2Facme%2Fjobs%2F12345%3Fgh_src%3Dlinkedin&urlHash=xyz123"--></code>
          </body>
        </html>
        """
        detail = parse_detail_html(html, "987654321")
        self.assertEqual(detail.title, "Solutions Engineer")
        self.assertEqual(detail.company, "Acme Corp")
        self.assertEqual(detail.location, "London, United Kingdom")
        self.assertEqual(
            detail.apply_url,
            "https://boards.greenhouse.io/acme/jobs/12345?gh_src=linkedin",
        )
        self.assertFalse(detail.easy_apply)
        self.assertEqual(detail.description, "Join our team.\nBuild demos\nWork with customers")

    def test_no_apply_url_sets_easy_apply_true(self) -> None:
        html = """
        <html>
          <body>
            <h1 class="top-card-layout__title">Backend Engineer</h1>
            <a class="topcard__org-name-link" href="https://www.linkedin.com/company/beta">Beta Ltd</a>
            <span class="topcard__flavor topcard__flavor--bullet">Manchester, UK</span>
            <div class="description__text"><p>Apply via LinkedIn.</p></div>
          </body>
        </html>
        """
        detail = parse_detail_html(html, "1122334455")
        self.assertIsNone(detail.apply_url)
        self.assertTrue(detail.easy_apply)
        self.assertEqual(detail.description, "Apply via LinkedIn.")


class TestExtractApplyUrl(unittest.TestCase):
    def test_extracts_decoded_external_apply_url(self) -> None:
        html = (
            '<code id="applyUrl"><!--"https://www.linkedin.com/jobs/view/externalApply/'
            '555?url=https%3A%2F%2Fjobs.lever.co%2Facme%2Fabc-123&amp;urlHash=h"--></code>'
        )
        self.assertEqual(extract_apply_url(html), "https://jobs.lever.co/acme/abc-123")

    def test_extracts_direct_url_when_not_wrapped(self) -> None:
        html = '<code id="applyUrl"><!--"https://careers.example.com/job/42"--></code>'
        self.assertEqual(extract_apply_url(html), "https://careers.example.com/job/42")

    def test_returns_none_when_absent(self) -> None:
        self.assertIsNone(extract_apply_url("<div>No apply url here</div>"))


if __name__ == "__main__":
    unittest.main()
