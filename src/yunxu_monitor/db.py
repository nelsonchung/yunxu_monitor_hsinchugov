"""SQLite database schema and persistence layer."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from yunxu_monitor.config import PolicyConfig

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS policies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    keywords_json TEXT NOT NULL DEFAULT '[]',
    stage TEXT NOT NULL DEFAULT '觀察中',
    last_event_at TEXT
);

CREATE TABLE IF NOT EXISTS raw_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL,
    source_key TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    file_path TEXT NOT NULL,
    record_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tenders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id TEXT NOT NULL,
    unit_name TEXT NOT NULL DEFAULT '',
    job_number TEXT NOT NULL,
    filename TEXT NOT NULL,
    announced_date TEXT NOT NULL,
    tender_type TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    dept_name TEXT NOT NULL DEFAULT '',
    budget_amount INTEGER,
    award_amount INTEGER,
    companies_json TEXT NOT NULL DEFAULT '[]',
    source_url TEXT NOT NULL DEFAULT '',
    tender_api_url TEXT NOT NULL DEFAULT '',
    policy_id TEXT,
    matched_keyword TEXT,
    inferred_stage TEXT,
    snapshot_id INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE(unit_id, job_number, filename),
    FOREIGN KEY(policy_id) REFERENCES policies(id),
    FOREIGN KEY(snapshot_id) REFERENCES raw_snapshots(id)
);

CREATE INDEX IF NOT EXISTS idx_tenders_announced_date ON tenders(announced_date DESC);
CREATE INDEX IF NOT EXISTS idx_tenders_policy_id ON tenders(policy_id);
CREATE INDEX IF NOT EXISTS idx_tenders_type ON tenders(tender_type);
"""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MonitorDB:
    """Thin SQLite wrapper for storing policies, snapshots, and tenders."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "MonitorDB":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def sync_policies(self, policies: list[PolicyConfig]) -> int:
        """Upsert policy watchlist definitions into the policies table."""
        sql = """
        INSERT INTO policies (id, name, category, department, keywords_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            category = excluded.category,
            department = excluded.department,
            keywords_json = excluded.keywords_json
        """
        for p in policies:
            self.conn.execute(
                sql,
                (p.id, p.name, p.category, p.department, json.dumps(p.keywords, ensure_ascii=False)),
            )
        self.conn.commit()
        return len(policies)

    def record_snapshot(
        self,
        source_type: str,
        source_key: str,
        file_path: Path,
        record_count: int,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO raw_snapshots (source_type, source_key, fetched_at, file_path, record_count)
            VALUES (?, ?, ?, ?, ?)
            """,
            (source_type, source_key, _utc_now_iso(), str(file_path), record_count),
        )
        self.conn.commit()
        assert cur.lastrowid is not None
        return int(cur.lastrowid)

    def upsert_tender(self, record: dict[str, Any], snapshot_id: int | None = None) -> bool:
        """Insert or update a tender notice. Returns True if newly inserted."""
        existing = self.conn.execute(
            "SELECT id FROM tenders WHERE unit_id = ? AND job_number = ? AND filename = ?",
            (record["unit_id"], record["job_number"], record["filename"]),
        ).fetchone()

        if existing is None:
            self.conn.execute(
                """
                INSERT INTO tenders (
                    unit_id, unit_name, job_number, filename, announced_date,
                    tender_type, title, dept_name, budget_amount, award_amount,
                    companies_json, source_url, tender_api_url,
                    policy_id, matched_keyword, inferred_stage, snapshot_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["unit_id"],
                    record.get("unit_name", ""),
                    record["job_number"],
                    record["filename"],
                    record["announced_date"],
                    record.get("tender_type", ""),
                    record["title"],
                    record.get("dept_name", ""),
                    record.get("budget_amount"),
                    record.get("award_amount"),
                    json.dumps(record.get("companies", []), ensure_ascii=False),
                    record.get("source_url", ""),
                    record.get("tender_api_url", ""),
                    record.get("policy_id"),
                    record.get("matched_keyword"),
                    record.get("inferred_stage"),
                    snapshot_id,
                    _utc_now_iso(),
                ),
            )
            is_new = True
        else:
            self.conn.execute(
                """
                UPDATE tenders
                SET policy_id = ?, matched_keyword = ?, inferred_stage = ?,
                    budget_amount = COALESCE(?, budget_amount),
                    award_amount = COALESCE(?, award_amount)
                WHERE id = ?
                """,
                (
                    record.get("policy_id"),
                    record.get("matched_keyword"),
                    record.get("inferred_stage"),
                    record.get("budget_amount"),
                    record.get("award_amount"),
                    existing["id"],
                ),
            )
            is_new = False

        return is_new

    def refresh_policy_states(self) -> None:
        """Update each policy's latest stage and last_event_at from matched tenders."""
        policies = self.conn.execute("SELECT id FROM policies").fetchall()
        for row in policies:
            pid = row["id"]
            latest = self.conn.execute(
                """
                SELECT announced_date, inferred_stage
                FROM tenders
                WHERE policy_id = ?
                ORDER BY announced_date DESC, id DESC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()
            if latest:
                self.conn.execute(
                    "UPDATE policies SET stage = ?, last_event_at = ? WHERE id = ?",
                    (latest["inferred_stage"] or "觀察中", latest["announced_date"], pid),
                )
        self.conn.commit()

    def get_summary_stats(self) -> dict[str, int]:
        total_tenders = self.conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]
        matched_tenders = self.conn.execute(
            "SELECT COUNT(*) FROM tenders WHERE policy_id IS NOT NULL"
        ).fetchone()[0]
        failed_tenders = self.conn.execute(
            "SELECT COUNT(*) FROM tenders WHERE tender_type LIKE '%無法決標%'"
        ).fetchone()[0]
        total_policies = self.conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
        active_policies = self.conn.execute(
            "SELECT COUNT(*) FROM policies WHERE last_event_at IS NOT NULL"
        ).fetchone()[0]
        return {
            "total_tenders": total_tenders,
            "matched_tenders": matched_tenders,
            "failed_tenders": failed_tenders,
            "total_policies": total_policies,
            "active_policies": active_policies,
        }

    def get_policies_with_counts(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT
                p.id, p.name, p.category, p.department, p.stage, p.last_event_at,
                COUNT(t.id) AS tender_count,
                SUM(CASE WHEN t.tender_type LIKE '%無法決標%' THEN 1 ELSE 0 END) AS failed_count
            FROM policies p
            LEFT JOIN tenders t ON t.policy_id = p.id
            GROUP BY p.id
            ORDER BY p.category, tender_count DESC, p.name
            """
        ).fetchall()

    def get_recent_matched_tenders(self, since_date: str | None = None, limit: int = 50) -> list[sqlite3.Row]:
        if since_date:
            return self.conn.execute(
                """
                SELECT t.*, p.name AS policy_name, p.category AS policy_category
                FROM tenders t
                JOIN policies p ON p.id = t.policy_id
                WHERE t.announced_date >= ?
                ORDER BY t.announced_date DESC, t.id DESC
                LIMIT ?
                """,
                (since_date, limit),
            ).fetchall()
        return self.conn.execute(
            """
            SELECT t.*, p.name AS policy_name, p.category AS policy_category
            FROM tenders t
            JOIN policies p ON p.id = t.policy_id
            ORDER BY t.announced_date DESC, t.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    def get_failed_tenders(self, since_date: str | None = None, limit: int = 30) -> list[sqlite3.Row]:
        if since_date:
            return self.conn.execute(
                """
                SELECT t.*, p.name AS policy_name
                FROM tenders t
                LEFT JOIN policies p ON p.id = t.policy_id
                WHERE t.tender_type LIKE '%無法決標%' AND t.announced_date >= ?
                ORDER BY t.announced_date DESC, t.id DESC
                LIMIT ?
                """,
                (since_date, limit),
            ).fetchall()
        return self.conn.execute(
            """
            SELECT t.*, p.name AS policy_name
            FROM tenders t
            LEFT JOIN policies p ON p.id = t.policy_id
            WHERE t.tender_type LIKE '%無法決標%'
            ORDER BY t.announced_date DESC, t.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
