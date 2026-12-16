from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from community_scout.models import RunReport

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    audience TEXT NOT NULL,
    provider TEXT NOT NULL,
    enricher TEXT,
    candidates INTEGER NOT NULL,
    kept INTEGER NOT NULL,
    usd_high REAL NOT NULL,
    report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS communities (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    member_count INTEGER,
    best_score REAL NOT NULL,
    last_run_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    data_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_communities_score ON communities(best_score DESC);
"""


class SqliteStore:
    """Persists run reports and the best-known record of every ranked community."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._memory_conn: sqlite3.Connection | None = None
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if str(self.path) == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._memory_conn.row_factory = sqlite3.Row
            yield self._memory_conn
            self._memory_conn.commit()
            return
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def save_run(self, report: RunReport) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report.run_id,
                    report.started_at.isoformat(),
                    report.audience,
                    report.provider,
                    report.enricher,
                    report.candidates,
                    report.kept,
                    report.estimate.usd_high,
                    report.model_dump_json(),
                ),
            )
            for item in report.results:
                c = item.community
                payload = json.dumps(
                    {"community": c.model_dump(mode="json"), "score": item.score.model_dump()}
                )
                conn.execute(
                    """
                    INSERT INTO communities VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        name = excluded.name,
                        url = excluded.url,
                        member_count = COALESCE(excluded.member_count, member_count),
                        best_score = MAX(best_score, excluded.best_score),
                        last_run_id = excluded.last_run_id,
                        updated_at = excluded.updated_at,
                        data_json = excluded.data_json
                    """,
                    (
                        c.key,
                        c.name,
                        c.url,
                        c.member_count,
                        item.score.total,
                        report.run_id,
                        c.fetched_at.isoformat(),
                        payload,
                    ),
                )

    def sum_usd_since(
        self, started_at_iso: str, *, exclude_providers: frozenset[str] | None = None
    ) -> float:
        query = "SELECT COALESCE(SUM(usd_high), 0) AS total FROM runs WHERE started_at >= ?"
        params: list[Any] = [started_at_iso]
        if exclude_providers:
            placeholders = ",".join("?" * len(exclude_providers))
            query += f" AND provider NOT IN ({placeholders})"
            params.extend(sorted(exclude_providers))
        with self._conn() as conn:
            row = conn.execute(query, params).fetchone()
        return float(row["total"] if row else 0.0)

    def count_paid_runs_since(
        self, started_at_iso: str, *, exclude_providers: frozenset[str] = frozenset({"fake"})
    ) -> int:
        placeholders = ",".join("?" * len(exclude_providers)) or "''"
        query = (
            "SELECT COUNT(*) AS cnt FROM runs WHERE started_at >= ? "
            f"AND provider NOT IN ({placeholders})"
        )
        params: list[Any] = [started_at_iso, *sorted(exclude_providers)]
        with self._conn() as conn:
            row = conn.execute(query, params).fetchone()
        return int(row["cnt"] if row else 0)

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT run_id, started_at, audience, provider, enricher, candidates, kept, "
                "usd_high FROM runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_run(self, run_id: str) -> RunReport | None:
        with self._conn() as conn:
            if run_id == "latest":
                row = conn.execute(
                    "SELECT report_json FROM runs ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT report_json FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
        return RunReport.model_validate_json(row["report_json"]) if row else None

    def count_communities(self, min_score: float = 0.0) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM communities WHERE best_score >= ?",
                (min_score,),
            ).fetchone()
        return int(row["c"] if row else 0)

    def top_communities(self, limit: int = 50, min_score: float = 0.0) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT data_json, best_score FROM communities WHERE best_score >= ? "
                "ORDER BY best_score DESC, member_count DESC LIMIT ?",
                (min_score, limit),
            ).fetchall()
        return [{**json.loads(row["data_json"]), "best_score": row["best_score"]} for row in rows]
