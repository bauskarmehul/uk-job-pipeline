from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def load_seen(data_dir: Path) -> dict[str, dict]:
    """Load seen.json from data_dir, returning an empty dict if missing."""
    path = Path(data_dir) / "seen.json"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def save_seen(data_dir: Path, seen: dict[str, dict]) -> None:
    """Atomically write seen.json in data_dir via a temporary file + replace."""
    target_dir = Path(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "seen.json"
    fd, tmp_name = tempfile.mkstemp(prefix=".seen_", suffix=".tmp", dir=target_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(seen, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def append_jsonl(path: Path, record: dict) -> None:
    """Append a single JSON record as a line to path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
