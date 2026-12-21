from __future__ import annotations

import copy
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ja.config import load_settings
from ja.linkedin import JobCard, JobDetail, LinkedInError
from ja.mcp_tools import PipelineTools, ToolError


class FakeClient:
    def __init__(self, cards=None, detail=None, error=None):
        self.cards = cards or []
        self._detail = detail
        self.error = error
        self.calls = []

    def search(self, query, location, jobage_days, page):
        self.calls.append(("search", query, location, jobage_days, page))
        if self.error:
            raise self.error
        return self.cards

    def detail(self, job_id):
        self.calls.append(("detail", job_id))
        if self.error:
            raise self.error
        return self._detail


class FakeSponsors:
    aliases: dict = {}

    def __init__(self, licensed):
        self.licensed = licensed

    def load(self):
        pass

    def match(self, company):
        if company in self.licensed:
            return [{"name": company, "town": "London", "rating": "A rating", "route": "Skilled Worker", "match": "exact"}]
        return []


def card(job_id, title, company):
    return JobCard(job_id, title, company, None, "London", "1 day ago", f"https://www.linkedin.com/jobs/view/{job_id}")


class TestPipelineTools(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.cfg = copy.deepcopy(load_settings(Path(__file__).resolve().parent.parent / "config" / "settings.example.toml"))
        self.cfg["paths"]["data_dir"] = base / "data"
        self.cfg["paths"]["shortlist_dir"] = base / "shortlists"
        self.today = date(2026, 12, 21)

    def tools(self, client=None, sponsors=None):
        return PipelineTools(
            settings_loader=lambda: self.cfg,
            client=client or FakeClient(),
            sponsors=sponsors or FakeSponsors({"Acme Ltd"}),
            today=lambda: self.today,
        )

    def test_search_applies_title_filter_and_defaults(self):
        client = FakeClient(cards=[card("1", "Solutions Engineer", "Acme"), card("2", "Junior Developer", "Beta")])
        result = self.tools(client).search_jobs("Solutions Engineer")
        self.assertEqual([j["job_id"] for j in result["jobs"]], ["1"])
        self.assertEqual(result["skipped_by_title_filter"][0]["job_id"], "2")
        self.assertEqual(client.calls[0], ("search", "Solutions Engineer", "United Kingdom", 3, 1))
        self.assertFalse(result["has_more"])

    def test_search_wraps_linkedin_error(self):
        with self.assertRaises(ToolError):
            self.tools(FakeClient(error=LinkedInError("HTTP 999"))).search_jobs("PM")

    def test_get_job_accepts_url_and_runs_filters(self):
        detail = JobDetail("42", "Solutions Engineer", "Acme Ltd", "London",
                           "Great role. Salary £60,000 - £70,000.", None, None, None, None,
                           "https://boards.greenhouse.io/acme/jobs/1", False, True)
        client = FakeClient(detail=detail)
        job = self.tools(client).get_job("https://www.linkedin.com/jobs/view/solutions-engineer-at-acme-4212345678/?trk=x")
        self.assertEqual(client.calls[0], ("detail", "4212345678"))
        self.assertTrue(job["filter"]["keep"], job["filter"])
        self.assertEqual(job["filter"]["salary_gbp_max"], 70000)

    def test_get_job_flags_hard_stop(self):
        detail = JobDetail("4300000043", "Solutions Engineer", "Acme Ltd", "London",
                           "We cannot sponsor visas.", None, None, None, None,
                           "https://x.example/apply", False, True)
        job = self.tools(FakeClient(detail=detail)).get_job("4300000043")
        self.assertFalse(job["filter"]["keep"])

    def test_get_job_rejects_bad_id(self):
        self.assertEqual(self.tools(FakeClient(detail=JobDetail("4400000001", "T", "Acme Ltd", None, "", None, None, None, None, None, True))).get_job("4400000001", check_filters=False)["job_id"], "4400000001")
        with self.assertRaises(ToolError):
            self.tools().get_job("not-a-job")

    def test_check_sponsor(self):
        t = self.tools()
        self.assertTrue(t.check_sponsor("Acme Ltd")["licensed"])
        self.assertFalse(t.check_sponsor("Nope")["licensed"])

    def _add(self, t, action="connect", text="Hi"):
        return t.outreach_add(company="Acme", name="Jane", profile_url="https://www.linkedin.com/in/jane",
                              relation="peer_same_role", action=action, text=text)

    def test_outreach_add_persists_and_validates(self):
        t = self.tools()
        c = self._add(t)
        self.assertEqual(c["status"], "drafted")
        self.assertEqual(t.outreach_list(company="Acme")["count"], 1)
        with self.assertRaises(ToolError):
            t.outreach_add(company="Acme", name="Bob", profile_url="u", relation="bad", action="connect")

    def test_outreach_connect_note_cap(self):
        t = self.tools()
        with self.assertRaises(ToolError):
            t.outreach_add(company="Acme", name="Bob", profile_url="u2", relation="alumni",
                           action="connect", text="x" * 201)

    def test_mark_refuses_self_approval_and_unapproved_send(self):
        t = self.tools()
        c = self._add(t)
        with self.assertRaises(ToolError):
            t.outreach_mark(c["id"], "approved")
        with self.assertRaises(ToolError):
            t.outreach_mark(c["id"], "sent")

    def test_mark_sent_after_approval_and_quota(self):
        self.cfg["networking"]["max_connects_per_day"] = 1
        t = self.tools()
        c1 = self._add(t)
        c2 = t.outreach_add(company="Acme", name="Bob", profile_url="https://www.linkedin.com/in/bob",
                            relation="alumni", action="connect", text="Hi")
        from outreach import cmd_approve_all
        from ja.outreach import OutreachStore
        store = OutreachStore(self.cfg["paths"]["data_dir"] / "outreach.json")
        cmd_approve_all(store, date.today().isoformat())
        self.assertEqual(t.outreach_mark(c1["id"], "sent")["status"], "sent")
        with self.assertRaises(ToolError):
            t.outreach_mark(c2["id"], "sent")

    def test_summary_and_drafts_markdown(self):
        t = self.tools()
        self._add(t)
        summary = t.outreach_summary()
        self.assertEqual(summary["company_states"], {"Acme": "no_outreach"})
        out = t.outreach_drafts_markdown("2026-12-21")
        self.assertIn("Jane", out["markdown"])
        self.assertTrue(Path(out["path"]).exists())


if __name__ == "__main__":
    unittest.main()
