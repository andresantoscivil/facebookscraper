from __future__ import annotations

from pathlib import Path

import pytest

from community_scout.audience.profile import load_audience


def test_load_audience_rejects_path_traversal(tmp_path: Path) -> None:
    (tmp_path / "us_men_35_plus.yaml").write_text(
        "id: us_men_35_plus\nname: Test\nniches: []\n", encoding="utf-8"
    )
    with pytest.raises(ValueError):
        load_audience("../../etc/passwd", tmp_path)
    with pytest.raises(ValueError):
        load_audience("secret/passwd.yaml", tmp_path)


def test_load_audience_by_id(tmp_path: Path) -> None:
    (tmp_path / "demo.yaml").write_text("id: demo\nname: Demo\nniches: []\n", encoding="utf-8")
    profile = load_audience("demo", tmp_path)
    assert profile.id == "demo"
