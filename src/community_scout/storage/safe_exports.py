"""Confine export file paths to the configured exports directory."""

from __future__ import annotations

from pathlib import Path

_ALLOWED_SUFFIXES = {".csv", ".json", ".jsonl"}


def resolve_safe_export(exports_dir: Path, raw: str) -> Path:
    """Resolve a user-supplied name to a path under ``exports_dir``."""
    name = Path(raw).name
    if not name or name in {".", ".."}:
        msg = "Export path must be a file name such as results.csv"
        raise ValueError(msg)
    suffix = Path(name).suffix.lower()
    if suffix not in _ALLOWED_SUFFIXES:
        msg = f"Unsupported export format '{suffix}'. Use .csv, .json or .jsonl"
        raise ValueError(msg)
    base = exports_dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    dest = (base / name).resolve()
    if not dest.is_relative_to(base):
        msg = "Export path must stay under the exports folder"
        raise ValueError(msg)
    return dest
