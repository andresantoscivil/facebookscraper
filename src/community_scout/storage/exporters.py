from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from community_scout.models import ScoredCommunity

CSV_COLUMNS = [
    "rank",
    "score",
    "name",
    "url",
    "member_count",
    "posts_per_day",
    "privacy",
    "locations",
    "matched_niches",
    "popularity",
    "activity",
    "niche_fit",
    "us_fit",
    "audience_fit",
    "notes",
    "source_provider",
    "source_query",
    "enriched_by",
]


def flatten(item: ScoredCommunity) -> dict[str, Any]:
    c, s = item.community, item.score
    return {
        "rank": item.rank,
        "score": s.total,
        "name": c.name,
        "url": c.url,
        "member_count": c.member_count,
        "posts_per_day": c.posts_per_day,
        "privacy": c.privacy,
        "locations": "; ".join(c.locations),
        "matched_niches": "; ".join(s.matched_niches),
        "popularity": s.popularity,
        "activity": s.activity,
        "niche_fit": s.niche_fit,
        "us_fit": s.us_fit,
        "audience_fit": s.audience_fit,
        "notes": "; ".join(s.notes),
        "source_provider": c.source_provider,
        "source_query": c.source_query,
        "enriched_by": c.enriched_by,
    }


def export_results_csv_bytes(results: list[ScoredCommunity]) -> bytes:
    """CSV with UTF-8 BOM so Excel / Google Sheets open accents correctly."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    writer.writerows(flatten(item) for item in results)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_flat_rows(rows: list[dict[str, Any]], path: Path | str) -> Path:
    """Write pre-flattened grid rows to CSV (same columns as :func:`flatten`)."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def export_results(
    results: list[ScoredCommunity],
    path: Path | str,
    *,
    under: Path | None = None,
) -> Path:
    """Write results as .csv, .json or .jsonl, chosen by the file extension."""
    path = Path(path).resolve()
    if under is not None:
        base = under.resolve()
        if not path.is_relative_to(base):
            msg = "Export path must stay under the exports folder"
            raise ValueError(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(flatten(item) for item in results)
    elif suffix == ".json":
        path.write_text(
            json.dumps([item.model_dump(mode="json") for item in results], indent=2),
            encoding="utf-8",
        )
    elif suffix == ".jsonl":
        with path.open("w", encoding="utf-8") as fh:
            for item in results:
                fh.write(item.model_dump_json() + "\n")
    else:
        raise ValueError(f"Unsupported export format '{suffix}'. Use .csv, .json or .jsonl")
    return path
