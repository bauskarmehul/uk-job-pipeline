from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from ja.outreach import OutreachStore
from outreach import cmd_approve_all, cmd_drafts_md


class TestOutreachStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store_path = Path(self.tmp.name) / "outreach.json"
        self.store = OutreachStore(self.store_path)

    def test_add_and_duplicate_returns_existing(self) -> None:
        c1 = self.store.add(
            company="Kpler",
            job_ids=["4478920345"],
            name="Jane Doe",
            profile_url="https://www.linkedin.com/in/janedoe",
            headline="SE at Kpler",
            relation="peer_same_role",
            action="connect",
            text="Hi Jane, would love to connect!",
        )
        self.assertTrue(c1["id"].startswith("c-"))
        self.assertEqual(c1["status"], "drafted")
        self.assertEqual(len(c1["history"]), 1)
        self.assertEqual(c1["history"][0]["status"], "drafted")

        c2 = self.store.add(
            company="Kpler",
            name="Jane Doe",
            profile_url="https://www.linkedin.com/in/janedoe",
            relation="peer_same_role",
            action="connect",
            text="Different text",
        )
        self.assertEqual(c1["id"], c2["id"])
        self.assertEqual(len(self.store.contacts), 1)

        # Save and reload roundtrip
        self.store.save()
        reloaded = OutreachStore(self.store_path)
        self.assertEqual(len(reloaded.contacts), 1)
        self.assertEqual(reloaded.contacts[0]["id"], c1["id"])

    def test_connect_note_length_rejection(self) -> None:
        long_text = "x" * 201
        with self.assertRaises(ValueError) as ctx:
            self.store.add(
                company="Kpler",
                name="Jane Doe",
                profile_url="https://www.linkedin.com/in/janedoe",
                relation="alumni",
                action="connect",
                text=long_text,
                connect_note_max_chars=200,
            )
        self.assertIn("201", str(ctx.exception))

    def test_status_history(self) -> None:
        c = self.store.add(
            company="Kpler",
            name="Jane Doe",
            profile_url="https://www.linkedin.com/in/janedoe",
            relation="alumni",
            action="connect",
            text="Hello",
        )
        self.store.set_status(c["id"], "approved")
        self.store.set_status(c["id"], "sent", note="Sent via Chrome")
        self.assertEqual(c["status"], "sent")
        self.assertEqual([h["status"] for h in c["history"]], ["drafted", "approved", "sent"])
        self.assertIn("Sent via Chrome", c["notes"])

    def test_sent_today_and_remaining_quota(self) -> None:
        today = date(2026, 12, 5)
        yesterday = today - timedelta(days=1)

        c1 = self.store.add(
            company="Kpler",
            name="A",
            profile_url="https://www.linkedin.com/in/a",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        c1["history"].append({"status": "sent", "at": f"{today.isoformat()}T10:00:00"})
        c1["status"] = "sent"

        c2 = self.store.add(
            company="Kpler",
            name="B",
            profile_url="https://www.linkedin.com/in/b",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        c2["history"].append({"status": "sent", "at": f"{yesterday.isoformat()}T10:00:00"})
        c2["status"] = "sent"

        c3 = self.store.add(
            company="Kpler",
            name="C",
            profile_url="https://www.linkedin.com/in/c",
            relation="post_engagement",
            action="comment",
            text="Great post!",
            post_url="https://www.linkedin.com/posts/123",
        )
        c3["history"].append({"status": "sent", "at": f"{today.isoformat()}T11:00:00"})
        c3["status"] = "sent"

        self.assertEqual(self.store.sent_today("connect", today), 1)
        self.assertEqual(self.store.sent_today("comment", today), 1)

        settings = {"networking": {"max_connects_per_day": 18, "max_comments_per_day": 5}}
        rem = self.store.remaining_quota(settings, today)
        self.assertEqual(rem, {"connect": 17, "comment": 4})

    def test_company_state_branches_and_ready_to_apply(self) -> None:
        today = date(2026, 12, 5)

        # no_outreach (empty + drafted only)
        self.assertEqual(self.store.company_state("EmptyCo", today, 3), "no_outreach")
        self.store.add(
            company="DraftCo",
            name="D",
            profile_url="https://www.linkedin.com/in/d",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        self.assertEqual(self.store.company_state("DraftCo", today, 3), "no_outreach")

        # waiting: sent 2 days ago (< 3)
        w = self.store.add(
            company="WaitCo",
            name="W",
            profile_url="https://www.linkedin.com/in/w",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        w["status"] = "sent"
        w["history"] = [{"status": "sent", "at": f"{(today - timedelta(days=2)).isoformat()}T09:00:00"}]
        self.assertEqual(self.store.company_state("WaitCo", today, 3), "waiting")

        # apply_now: sent exactly 3 days ago (>= 3)
        a = self.store.add(
            company="ApplyCo",
            name="A",
            profile_url="https://www.linkedin.com/in/a",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        a["status"] = "accepted"
        a["history"] = [{"status": "sent", "at": f"{(today - timedelta(days=3)).isoformat()}T09:00:00"}]
        self.assertEqual(self.store.company_state("ApplyCo", today, 3), "apply_now")

        # replied
        r = self.store.add(
            company="ReplyCo",
            name="R",
            profile_url="https://www.linkedin.com/in/r",
            relation="alumni",
            action="connect",
            text="Hi",
        )
        r["status"] = "replied"
        self.assertEqual(self.store.company_state("ReplyCo", today, 3), "replied")

        # referred
        ref = self.store.add(
            company="RefCo",
            name="Ref",
            profile_url="https://www.linkedin.com/in/ref",
            relation="first_degree_at_company",
            action="message",
            text="Hi",
        )
        ref["status"] = "referred"
        self.assertEqual(self.store.company_state("RefCo", today, 3), "referred")

        ready = self.store.ready_to_apply(today, 3)
        self.assertEqual(set(ready), {"ApplyCo", "ReplyCo", "RefCo"})

    def test_approve_all_and_drafts_md(self) -> None:
        target_date = "2026-12-05"
        c1 = self.store.add(
            company="Kpler",
            name="Jane Doe",
            profile_url="https://www.linkedin.com/in/janedoe",
            relation="peer_same_role",
            action="connect",
            text="Hi Jane!",
        )
        c1["history"][0]["at"] = f"{target_date}T08:00:00"

        c2 = self.store.add(
            company="Kpler",
            name="John Smith",
            profile_url="https://www.linkedin.com/in/johnsmith",
            relation="alumni",
            action="connect",
            text="Hi John!",
        )
        c2["history"][0]["at"] = "2026-12-04T08:00:00"

        settings = {"networking": {"max_connects_per_day": 1, "max_comments_per_day": 5}}
        shortlist_dir = Path(self.tmp.name) / "shortlists"
        md_path = cmd_drafts_md(
            self.store, settings, target_date, shortlist_dir, today=date(2026, 12, 5)
        )
        md_text = md_path.read_text(encoding="utf-8")
        self.assertIn(c1["id"], md_text)
        self.assertIn(c2["id"], md_text)
        self.assertIn("Remaining quota", md_text)
        self.assertIn("WARNING:", md_text)

        approved = cmd_approve_all(self.store, target_date)
        self.assertEqual(approved, 1)
        self.assertEqual(c1["status"], "approved")
        self.assertEqual(c2["status"], "drafted")


if __name__ == "__main__":
    unittest.main()
