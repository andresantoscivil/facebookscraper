from __future__ import annotations

from pathlib import Path

import pytest

from community_scout.storage.safe_exports import resolve_safe_export


def test_resolve_safe_export_uses_basename(tmp_path: Path) -> None:
    exports = tmp_path / "exports"
    dest = resolve_safe_export(exports, "/etc/passwd/../../../evil.csv")
    assert dest.parent == exports.resolve()
    assert dest.name == "evil.csv"


def test_resolve_safe_export_rejects_unknown_suffix(tmp_path: Path) -> None:
    exports = tmp_path / "exports"
    with pytest.raises(ValueError, match="Unsupported export"):
        resolve_safe_export(exports, "payload.exe")
