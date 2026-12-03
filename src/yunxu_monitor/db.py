"""SQLite database schema and persistence layer (Phase 1 + Phase 2)."""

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
    progress_pct REAL,
    target_date TEXT,
    latest_summary TEXT,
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

CREATE TABLE IF NOT EXISTS gov_news (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id TEXT NOT NULL,
    feed_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL UNIQUE,
    published_date TEXT NOT NULL,
    title TEXT NOT NULL,
    writer TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    categories_json TEXT NOT NULL DEFAULT '[]',
    body_text TEXT NOT NULL DEFAULT '',
    policy_id TEXT,
    matched_keyword TEXT,
    inferred_stage TEXT,
    extracted_progress REAL,
    extracted_target_date TEXT,
    summary TEXT,
    is_milestone INTEGER NOT NULL DEFAULT 0,
    analyzed_by TEXT NOT NULL DEFAULT 'rule',
    snapshot_id INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY(policy_id) REFERENCES policies(id),
    FOREIGN KEY(snapshot_id) REFERENCES raw_snapshots(id)
);

CREATE INDEX IF NOT EXISTS idx_tenders_announced_date ON tenders(announced_date DESC);
CREATE INDEX IF NOT EXISTS idx_tenders_policy_id ON tenders(policy_id);
CREATE INDEX IF NOT EXISTS idx_tenders_type ON tenders(tender_type);
CREATE INDEX IF NOT EXISTS idx_gov_news_published_date ON gov_news(published_date DESC);
CREATE INDEX IF NOT EXISTS idx_gov_news_policy_id ON gov_news(policy_id);
"""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class MonitorDB:
    """Thin SQLite wrapper for storing policies, snapshots, tenders, and gov news."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.executescript(SCHEMA_SQL)
        self._migrate_schema()
        self.conn.commit()

    def _migrate_schema(self) -> None:
        """Safely add Phase 2 columns to existing Phase 1 databases."""
        cols = {
            row["name"]
            for row in self.conn.execute("PRAGMA table_info(policies)").fetchall()
        }
        if "progress_pct" not in cols:
            self.conn.execute("ALTER TABLE policies ADD COLUMN progress_pct REAL")
        if "target_date" not in cols:
            self.conn.execute("ALTER TABLE policies ADD COLUMN target_date TEXT")
        if "latest_summary" not in cols:
            self.conn.execute("ALTER TABLE policies ADD COLUMN latest_summary TEXT")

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
            return True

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
        return False

    def upsert_gov_news(self, record: dict[str, Any], snapshot_id: int | None = None) -> bool:
        """Insert or update a Hsinchu County Gov news/announcement item. Returns True if newly inserted."""
        existing = self.conn.execute(
            "SELECT id, analyzed_by FROM gov_news WHERE source_url = ?",
            (record["source_url"],),
        ).fetchone()

        if existing is None:
            self.conn.execute(
                """
                INSERT INTO gov_news (
                    feed_id, feed_name, source_url, published_date, title,
                    writer, contact, categories_json, body_text,
                    policy_id, matched_keyword, inferred_stage,
                    extracted_progress, extracted_target_date, summary,
                    is_milestone, analyzed_by, snapshot_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["feed_id"],
                    record.get("feed_name", ""),
                    record["source_url"],
                    record["published_date"],
                    record["title"],
                    record.get("writer", ""),
                    record.get("contact", ""),
                    json.dumps(record.get("categories", []), ensure_ascii=False),
                    record.get("body_text", ""),
                    record.get("policy_id"),
                    record.get("matched_keyword"),
                    record.get("inferred_stage"),
                    record.get("extracted_progress"),
                    record.get("extracted_target_date"),
                    record.get("summary"),
                    1 if record.get("is_milestone") else 0,
                    record.get("analyzed_by", "rule"),
                    snapshot_id,
                    _utc_now_iso(),
                ),
            )
            return True

        # Preserve LLM analysis if already analyzed by LLM unless overwritten explicitly
        keep_llm = existing["analyzed_by"] == "llm" and record.get("analyzed_by") != "llm"
        if keep_llm:
            self.conn.execute(
                "UPDATE gov_news SET policy_id = ?, matched_keyword = ? WHERE id = ?",
                (record.get("policy_id"), record.get("matched_keyword"), existing["id"]),
            )
        else:
            self.conn.execute(
                """
                UPDATE gov_news
                SET policy_id = ?, matched_keyword = ?, inferred_stage = ?,
                    extracted_progress = COALESCE(?, extracted_progress),
                    extracted_target_date = COALESCE(?, extracted_target_date),
                    summary = COALESCE(?, summary),
                    is_milestone = ?,
                    analyzed_by = ?
                WHERE id = ?
                """,
                (
                    record.get("policy_id"),
                    record.get("matched_keyword"),
                    record.get("inferred_stage"),
                    record.get("extracted_progress"),
                    record.get("extracted_target_date"),
                    record.get("summary"),
                    1 if record.get("is_milestone") else 0,
                    record.get("analyzed_by", "rule"),
                    existing["id"],
                ),
            )
        return False

    def get_news_for_llm_analysis(self, limit: int = 20) -> list[sqlite3.Row]:
        """Return matched gov_news items not yet analyzed by LLM."""
        return self.conn.execute(
            """
            SELECT n.*, p.name AS policy_name
            FROM gov_news n
            JOIN policies p ON p.id = n.policy_id
            WHERE n.analyzed_by != 'llm'
            ORDER BY n.published_date DESC, n.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    def update_news_analysis(
        self,
        news_id: int,
        summary: str | None,
        inferred_stage: str | None,
        extracted_progress: float | None,
        extracted_target_date: str | None,
        is_milestone: bool,
        analyzed_by: str = "llm",
    ) -> None:
        self.conn.execute(
            """
            UPDATE gov_news
            SET summary = COALESCE(?, summary),
                inferred_stage = COALESCE(?, inferred_stage),
                extracted_progress = COALESCE(?, extracted_progress),
                extracted_target_date = COALESCE(?, extracted_target_date),
                is_milestone = ?,
                analyzed_by = ?
            WHERE id = ?
            """,
            (
                summary,
                inferred_stage,
                extracted_progress,
                extracted_target_date,
                1 if is_milestone else 0,
                analyzed_by,
                news_id,
            ),
        )

    def refresh_policy_states(self) -> None:
        """Update each policy's latest stage, progress_pct, target_date, and last_event_at from tenders & news."""
        policies = self.conn.execute("SELECT id FROM policies").fetchall()
        for row in policies:
            pid = row["id"]
            latest_tender = self.conn.execute(
                """
                SELECT announced_date AS dt, inferred_stage AS stage, title AS summary
                FROM tenders
                WHERE policy_id = ?
                ORDER BY announced_date DESC, id DESC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()

            latest_news = self.conn.execute(
                """
                SELECT published_date AS dt, inferred_stage AS stage,
                       COALESCE(summary, title) AS summary,
                       extracted_progress, extracted_target_date
                FROM gov_news
                WHERE policy_id = ?
                ORDER BY published_date DESC, id DESC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()

            latest_progress = self.conn.execute(
                """
                SELECT extracted_progress FROM gov_news
                WHERE policy_id = ? AND extracted_progress IS NOT NULL
                ORDER BY published_date DESC, id DESC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()

            latest_target = self.conn.execute(
                """
                SELECT extracted_target_date FROM gov_news
                WHERE policy_id = ? AND extracted_target_date IS NOT NULL
                ORDER BY published_date DESC, id DESC
                LIMIT 1
                """,
                (pid,),
            ).fetchone()

            candidates = []
            if latest_tender:
                candidates.append((latest_tender["dt"], latest_tender["stage"], latest_tender["summary"]))
            if latest_news:
                candidates.append((latest_news["dt"], latest_news["stage"], latest_news["summary"]))

            if candidates:
                candidates.sort(key=lambda x: x[0] or "", reverse=True)
                best_dt, best_stage, best_summary = candidates[0]
                self.conn.execute(
                    """
                    UPDATE policies
                    SET stage = ?,
                        last_event_at = ?,
                        latest_summary = ?,
                        progress_pct = ?,
                        target_date = ?
                    WHERE id = ?
                    """,
                    (
                        best_stage or "觀察中",
                        best_dt,
                        best_summary,
                        latest_progress["extracted_progress"] if latest_progress else None,
                        latest_target["extracted_target_date"] if latest_target else None,
                        pid,
                    ),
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
        total_news = self.conn.execute("SELECT COUNT(*) FROM gov_news").fetchone()[0]
        matched_news = self.conn.execute(
            "SELECT COUNT(*) FROM gov_news WHERE policy_id IS NOT NULL"
        ).fetchone()[0]
        total_policies = self.conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
        active_policies = self.conn.execute(
            "SELECT COUNT(*) FROM policies WHERE last_event_at IS NOT NULL"
        ).fetchone()[0]
        return {
            "total_tenders": total_tenders,
            "matched_tenders": matched_tenders,
            "failed_tenders": failed_tenders,
            "total_news": total_news,
            "matched_news": matched_news,
            "total_policies": total_policies,
            "active_policies": active_policies,
        }

    def get_policies_with_counts(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            """
            SELECT
                p.id, p.name, p.category, p.department, p.stage,
                p.progress_pct, p.target_date, p.latest_summary, p.last_event_at,
                (SELECT COUNT(*) FROM tenders t WHERE t.policy_id = p.id) AS tender_count,
                (SELECT COUNT(*) FROM tenders t WHERE t.policy_id = p.id AND t.tender_type LIKE '%無法決標%') AS failed_count,
                (SELECT COUNT(*) FROM gov_news n WHERE n.policy_id = p.id) AS news_count
            FROM policies p
            ORDER BY p.category, (tender_count + news_count) DESC, p.name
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

    def get_recent_matched_news(self, since_date: str | None = None, limit: int = 30) -> list[sqlite3.Row]:
        if since_date:
            return self.conn.execute(
                """
                SELECT n.*, p.name AS policy_name, p.category AS policy_category
                FROM gov_news n
                JOIN policies p ON p.id = n.policy_id
                WHERE n.published_date >= ?
                ORDER BY n.published_date DESC, n.id DESC
                LIMIT ?
                """,
                (since_date, limit),
            ).fetchall()
        return self.conn.execute(
            """
            SELECT n.*, p.name AS policy_name, p.category AS policy_category
            FROM gov_news n
            JOIN policies p ON p.id = n.policy_id
            ORDER BY n.published_date DESC, n.id DESC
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

    def get_policy(self, policy_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            """
            SELECT
                p.id, p.name, p.category, p.department, p.keywords_json, p.stage,
                p.progress_pct, p.target_date, p.latest_summary, p.last_event_at,
                (SELECT COUNT(*) FROM tenders t WHERE t.policy_id = p.id) AS tender_count,
                (SELECT COUNT(*) FROM tenders t WHERE t.policy_id = p.id AND t.tender_type LIKE '%無法決標%') AS failed_count,
                (SELECT COUNT(*) FROM gov_news n WHERE n.policy_id = p.id) AS news_count
            FROM policies p
            WHERE p.id = ?
            """,
            (policy_id,),
        ).fetchone()

    def get_policy_timeline(self, policy_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Merge tenders and gov_news for a single policy sorted by date DESC."""
        tenders = self.conn.execute(
            """
            SELECT announced_date, tender_type, title, dept_name, job_number,
                   budget_amount, award_amount, source_url, matched_keyword, inferred_stage
            FROM tenders
            WHERE policy_id = ?
            ORDER BY announced_date DESC, id DESC
            LIMIT ?
            """,
            (policy_id, limit),
        ).fetchall()

        news = self.conn.execute(
            """
            SELECT published_date, feed_name, title, writer, summary,
                   extracted_progress, extracted_target_date, is_milestone,
                   source_url, matched_keyword, inferred_stage
            FROM gov_news
            WHERE policy_id = ?
            ORDER BY published_date DESC, id DESC
            LIMIT ?
            """,
            (policy_id, limit),
        ).fetchall()

        events: list[dict[str, Any]] = []
        for t in tenders:
            events.append(
                {
                    "date": t["announced_date"],
                    "source_type": "tender",
                    "badge": t["tender_type"] or "標案",
                    "stage": t["inferred_stage"] or "",
                    "title": t["title"],
                    "subtitle": f"承辦：{t['dept_name'] or '—'}｜案號：{t['job_number']}",
                    "summary": "",
                    "source_url": t["source_url"],
                    "matched_keyword": t["matched_keyword"],
                    "is_failed": "無法決標" in (t["tender_type"] or ""),
                    "is_milestone": "決標公告" in (t["tender_type"] or "") and "無法決標" not in (t["tender_type"] or ""),
                }
            )
        for n in news:
            events.append(
                {
                    "date": n["published_date"],
                    "source_type": "news",
                    "badge": n["feed_name"] or "縣府新聞",
                    "stage": n["inferred_stage"] or "",
                    "title": n["title"],
                    "subtitle": f"發布：{n['writer'] or '新竹縣政府'}",
                    "summary": n["summary"] or "",
                    "source_url": n["source_url"],
                    "matched_keyword": n["matched_keyword"],
                    "is_failed": False,
                    "is_milestone": bool(n["is_milestone"]),
                }
            )

        events.sort(key=lambda e: e["date"] or "", reverse=True)
        return events[:limit]

    def search_tenders(
        self,
        q: str | None = None,
        policy_id: str | None = None,
        failed_only: bool = False,
        limit: int = 50,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if q:
            clauses.append("(t.title LIKE ? OR t.dept_name LIKE ? OR t.job_number LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if policy_id:
            clauses.append("t.policy_id = ?")
            params.append(policy_id)
        if failed_only:
            clauses.append("t.tender_type LIKE '%無法決標%'")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        return self.conn.execute(
            f"""
            SELECT t.*, p.name AS policy_name
            FROM tenders t
            LEFT JOIN policies p ON p.id = t.policy_id
            {where_sql}
            ORDER BY t.announced_date DESC, t.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

    def search_news(
        self,
        q: str | None = None,
        policy_id: str | None = None,
        limit: int = 50,
    ) -> list[sqlite3.Row]:
        clauses: list[str] = []
        params: list[Any] = []
        if q:
            clauses.append("(n.title LIKE ? OR n.body_text LIKE ? OR n.writer LIKE ?)")
            like = f"%{q}%"
            params.extend([like, like, like])
        if policy_id:
            clauses.append("n.policy_id = ?")
            params.append(policy_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        return self.conn.execute(
            f"""
            SELECT n.*, p.name AS policy_name
            FROM gov_news n
            LEFT JOIN policies p ON p.id = n.policy_id
            {where_sql}
            ORDER BY n.published_date DESC, n.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
