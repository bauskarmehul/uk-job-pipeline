from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ja.store import append_jsonl, load_seen, save_seen


class TestStore(unittest.TestCase):
    def test_load_seen_missing_returns_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_seen(Path(tmp)), {})

    def test_save_and_load_seen_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            seen = {
                "123": {
                    "first_seen": "2026-12-05",
                    "status": "kept",
                    "reason": "",
                },
                "456": {
                    "first_seen": "2026-12-05",
                    "status": "dropped",
                    "reason": "title: junior",
                },
            }
            save_seen(data_dir, seen)
            self.assertEqual(load_seen(data_dir), seen)
            leftovers = [p for p in data_dir.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])

    def test_append_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "events.jsonl"
            append_jsonl(log_path, {"id": 1, "msg": "hello — world"})
            append_jsonl(log_path, {"id": 2, "msg": "ok"})
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[0]), {"id": 1, "msg": "hello — world"})
            self.assertEqual(json.loads(lines[1]), {"id": 2, "msg": "ok"})


if __name__ == "__main__":
    unittest.main()
