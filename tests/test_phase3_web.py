"""Integration tests for Phase 3 FastAPI dashboard and REST API."""

from pathlib import Path

from fastapi.testclient import TestClient

from yunxu_monitor.config import PolicyConfig
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.web import create_app


def _seed_test_env(tmp_path: Path) -> tuple[Path, Path]:
    cfg_path = tmp_path / "watchlist.yaml"
    cfg_path.write_text(
        """
pcc:
  api_base: "https://pcc-api.openfun.app/api"
  unit_ids:
    - id: "3.76.44"
      name: "新竹縣政府"
anomaly:
  stale_days: 90
  repeated_failed_threshold: 2
policies:
  - id: "traffic-tai1-alt"
    name: "台1線替代道路"
    category: "十大交通建設"
    department: "工務處"
    keywords: ["台1線替代道路"]
""",
        encoding="utf-8",
    )

    db_path = tmp_path / "test_web.db"
    policies = [
        PolicyConfig(
            id="traffic-tai1-alt",
            name="台1線替代道路",
            category="十大交通建設",
            department="工務處",
            keywords=["台1線替代道路"],
        )
    ]
    with MonitorDB(db_path) as db:
        db.sync_policies(policies)
        db.upsert_tender(
            {
                "unit_id": "3.76.44",
                "unit_name": "新竹縣政府",
                "job_number": "T115-01",
                "filename": "BDM-01",
                "announced_date": "2026-11-30",
                "tender_type": "決標公告",
                "title": "台1線替代道路新闢工程",
                "dept_name": "工務處",
                "source_url": "https://web.pcc.gov.tw/example",
                "policy_id": "traffic-tai1-alt",
                "matched_keyword": "台1線替代道路",
                "inferred_stage": "已決標/執行中",
            }
        )
        db.upsert_gov_news(
            {
                "feed_id": "hsinchu-news",
                "feed_name": "縣府新聞",
                "source_url": "https://www.hsinchu.gov.tw/News_Content.aspx?n=153&s=1",
                "published_date": "2026-12-01",
                "title": "台1線替代道路進度超前",
                "writer": "工務處",
                "body_text": "工程進度達 75%",
                "policy_id": "traffic-tai1-alt",
                "matched_keyword": "台1線替代道路",
                "inferred_stage": "施工中",
                "extracted_progress": 75.0,
                "summary": "工程進度達 75%",
                "is_milestone": True,
                "analyzed_by": "rule",
            }
        )
        db.conn.commit()
        db.refresh_policy_states()

    return db_path, cfg_path


def test_dashboard_html_and_api_routes(tmp_path: Path):
    db_path, cfg_path = _seed_test_env(tmp_path)
    app = create_app(db_path=db_path, config_path=cfg_path)
    client = TestClient(app)

    # Home HTML
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "台1線替代道路" in r_home.text
    assert "75.0%" in r_home.text

    # Policy detail HTML
    r_detail = client.get("/policies/traffic-tai1-alt")
    assert r_detail.status_code == 200
    assert "台1線替代道路新闢工程" in r_detail.text
    assert "台1線替代道路進度超前" in r_detail.text

    # 404 check
    assert client.get("/policies/nonexistent").status_code == 404

    # Search HTML
    r_search = client.get("/search?q=替代道路")
    assert r_search.status_code == 200
    assert "台1線替代道路新闢工程" in r_search.text

    # JSON APIs
    r_stats = client.get("/api/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["total_tenders"] == 1
    assert r_stats.json()["total_news"] == 1

    r_policies = client.get("/api/policies?category=十大交通建設")
    assert r_policies.status_code == 200
    assert len(r_policies.json()) == 1

    r_api_detail = client.get("/api/policies/traffic-tai1-alt")
    assert r_api_detail.status_code == 200
    assert len(r_api_detail.json()["timeline"]) == 2

    r_alerts = client.get("/api/alerts")
    assert r_alerts.status_code == 200
    assert any(a["kind"] == "milestone" for a in r_alerts.json())

    r_tenders = client.get("/api/tenders?q=替代道路")
    assert r_tenders.status_code == 200
    assert len(r_tenders.json()) == 1

    r_news = client.get("/api/news?q=進度超前")
    assert r_news.status_code == 200
    assert len(r_news.json()) == 1
