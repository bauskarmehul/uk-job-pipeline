from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_settings(path: Path | None = None) -> dict:
    """Load settings from TOML and resolve relative data/shortlist paths."""
    target = path if path is not None else ROOT / "config" / "settings.toml"
    if path is None and not target.exists():
        target = ROOT / "config" / "settings.example.toml"
    # utf-8-sig: tolerate a BOM (Windows editors / PowerShell add one and tomllib rejects it)
    data = tomllib.loads(target.read_text(encoding="utf-8-sig"))

    paths = data.get("paths")
    if isinstance(paths, dict):
        for key in ("data_dir", "shortlist_dir"):
            if key in paths and isinstance(paths[key], str):
                p = Path(paths[key])
                paths[key] = p if p.is_absolute() else ROOT / p

    return data
