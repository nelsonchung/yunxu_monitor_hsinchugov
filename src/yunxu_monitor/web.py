"""FastAPI web dashboard and REST API for yunxu-monitor (Phase 3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from yunxu_monitor.analyzer import analyze_with_rules
from yunxu_monitor.anomaly import detect_anomalies
from yunxu_monitor.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_SNAPSHOT_DIR,
    load_config,
)
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.gov_news_collector import fetch_gov_news_feed
from yunxu_monitor.matcher import match_policy
from yunxu_monitor.pcc_collector import fetch_unit_tenders

TEMPLATES_DIR = Path(__file__).parent / "templates"


def _row_to_dict(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def create_app(
    db_path: Path = DEFAULT_DB_PATH,
    config_path: Path = DEFAULT_CONFIG_PATH,
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="新竹縣政府施政進度追蹤儀表板",
        description="整合政府採購標案 API 與新竹縣政府 OpenData 新聞/公告之施政監控系統",
        version="0.3.0",
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def _open_db() -> MonitorDB:
        return MonitorDB(db_path)

    # -------------------------
    # HTML Dashboard Routes
    # -------------------------

    @app.get("/", response_class=HTMLResponse)
    def dashboard_home(
        request: Request,
        category: str | None = Query(default=None),
        stage: str | None = Query(default=None),
    ) -> HTMLResponse:
        cfg = load_config(config_path)
        with _open_db() as db:
            stats = db.get_summary_stats()
            all_policies = [_row_to_dict(r) for r in db.get_policies_with_counts()]
            alerts = detect_anomalies(db, cfg=cfg.anomaly)
            recent_tenders = [_row_to_dict(r) for r in db.get_recent_matched_tenders(limit=15)]
            recent_news = [_row_to_dict(r) for r in db.get_recent_matched_news(limit=10)]

        categories = sorted({p["category"] for p in all_policies})
        stages = sorted({p["stage"] for p in all_policies if p["stage"]})

        filtered = all_policies
        if category:
            filtered = [p for p in filtered if p["category"] == category]
        if stage:
            filtered = [p for p in filtered if p["stage"] == stage]

        high_alerts = [a for a in alerts if a.severity == "HIGH"]
        medium_alerts = [a for a in alerts if a.severity == "MEDIUM"]
        milestones = [a for a in alerts if a.kind == "milestone"]

        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "stats": stats,
                "policies": filtered,
                "categories": categories,
                "stages": stages,
                "selected_category": category or "",
                "selected_stage": stage or "",
                "high_alerts": high_alerts,
                "medium_alerts": medium_alerts,
                "milestones": milestones,
                "recent_tenders": recent_tenders,
                "recent_news": recent_news,
            },
        )

    @app.get("/policies/{policy_id}", response_class=HTMLResponse)
    def policy_detail_page(request: Request, policy_id: str) -> HTMLResponse:
        with _open_db() as db:
            row = db.get_policy(policy_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Policy not found")
            policy = _row_to_dict(row)
            policy["keywords"] = json.loads(policy.get("keywords_json") or "[]")
            timeline = db.get_policy_timeline(policy_id, limit=100)

        return templates.TemplateResponse(
            request=request,
            name="policy_detail.html",
            context={"policy": policy, "timeline": timeline},
        )

    @app.get("/search", response_class=HTMLResponse)
    def search_page(
        request: Request,
        q: str = Query(default=""),
        failed_only: bool = Query(default=False),
    ) -> HTMLResponse:
        query_text = q.strip()
        with _open_db() as db:
            tenders = (
                [_row_to_dict(r) for r in db.search_tenders(q=query_text or None, failed_only=failed_only, limit=60)]
                if (query_text or failed_only)
                else []
            )
            news = (
                [_row_to_dict(r) for r in db.search_news(q=query_text, limit=40)]
                if query_text
                else []
            )

        return templates.TemplateResponse(
            request=request,
            name="search.html",
            context={
                "q": query_text,
                "failed_only": failed_only,
                "tenders": tenders,
                "news": news,
            },
        )

    # -------------------------
    # JSON REST API Routes
    # -------------------------

    @app.get("/api/stats")
    def api_stats() -> dict[str, int]:
        with _open_db() as db:
            return db.get_summary_stats()

    @app.get("/api/policies")
    def api_policies(
        category: str | None = Query(default=None),
        stage: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        with _open_db() as db:
            rows = [_row_to_dict(r) for r in db.get_policies_with_counts()]
        if category:
            rows = [r for r in rows if r["category"] == category]
        if stage:
            rows = [r for r in rows if r["stage"] == stage]
        return rows

    @app.get("/api/policies/{policy_id}")
    def api_policy_detail(policy_id: str) -> dict[str, Any]:
        with _open_db() as db:
            row = db.get_policy(policy_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Policy not found")
            policy = _row_to_dict(row)
            policy["keywords"] = json.loads(policy.get("keywords_json") or "[]")
            timeline = db.get_policy_timeline(policy_id, limit=100)
        return {"policy": policy, "timeline": timeline}

    @app.get("/api/alerts")
    def api_alerts() -> list[dict[str, str]]:
        cfg = load_config(config_path)
        with _open_db() as db:
            alerts = detect_anomalies(db, cfg=cfg.anomaly)
        return [
            {
                "kind": a.kind,
                "severity": a.severity,
                "policy_id": a.policy_id,
                "policy_name": a.policy_name,
                "message": a.message,
            }
            for a in alerts
        ]

    @app.get("/api/tenders")
    def api_tenders(
        q: str | None = Query(default=None),
        policy_id: str | None = Query(default=None),
        failed_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        with _open_db() as db:
            return [_row_to_dict(r) for r in db.search_tenders(q=q, policy_id=policy_id, failed_only=failed_only, limit=limit)]

    @app.get("/api/news")
    def api_news(
        q: str | None = Query(default=None),
        policy_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        with _open_db() as db:
            return [_row_to_dict(r) for r in db.search_news(q=q, policy_id=policy_id, limit=limit)]

    @app.post("/api/sync")
    def api_sync(pages: int = Query(default=1, ge=1, le=5)) -> dict[str, int]:
        cfg = load_config(config_path)
        tenders_new = 0
        news_new = 0
        with _open_db() as db:
            db.sync_policies(cfg.policies)
            for unit in cfg.units:
                records, snap_paths = fetch_unit_tenders(
                    api_base=cfg.pcc_api_base,
                    unit_id=unit.id,
                    pages=pages,
                    snapshot_dir=snapshot_dir,
                )
                snap_id = (
                    db.record_snapshot("pcc_listbyunit", unit.id, snap_paths[0], len(records))
                    if snap_paths
                    else None
                )
                for rec in records:
                    m = match_policy(rec["title"], cfg.policies, tender_type=rec["tender_type"])
                    rec["policy_id"] = m.policy_id
                    rec["matched_keyword"] = m.matched_keyword
                    rec["inferred_stage"] = m.inferred_stage
                    if db.upsert_tender(rec, snapshot_id=snap_id):
                        tenders_new += 1

            for feed in cfg.news_feeds:
                items, snap_path = fetch_gov_news_feed(
                    feed_id=feed.id,
                    feed_name=feed.name,
                    url=feed.url,
                    snapshot_dir=snapshot_dir,
                )
                snap_id = (
                    db.record_snapshot("gov_news_json", feed.id, snap_path, len(items))
                    if snap_path
                    else None
                )
                for item in items:
                    m = match_policy(item["title"], cfg.policies, body_text=item["body_text"])
                    analysis = analyze_with_rules(item["title"], item["body_text"])
                    item.update(
                        {
                            "policy_id": m.policy_id,
                            "matched_keyword": m.matched_keyword,
                            "inferred_stage": analysis.inferred_stage,
                            "extracted_progress": analysis.extracted_progress,
                            "extracted_target_date": analysis.extracted_target_date,
                            "summary": analysis.summary,
                            "is_milestone": analysis.is_milestone,
                            "analyzed_by": analysis.analyzed_by,
                        }
                    )
                    if db.upsert_gov_news(item, snapshot_id=snap_id):
                        news_new += 1

            db.conn.commit()
            db.refresh_policy_states()
            stats = db.get_summary_stats()

        return {
            "tenders_new": tenders_new,
            "news_new": news_new,
            "total_tenders": stats["total_tenders"],
            "total_news": stats["total_news"],
        }

    return app
