"""Unit tests for Phase 2 components (gov_news_collector, analyzer, anomaly, multi-source report)."""

from datetime import date
from pathlib import Path

from yunxu_monitor.analyzer import (
    analyze_with_rules,
    extract_progress_pct,
    extract_target_date,
)
from yunxu_monitor.anomaly import detect_anomalies
from yunxu_monitor.config import AnomalyConfig, PolicyConfig
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.gov_news_collector import (
    normalize_gov_news_item,
    parse_gov_date,
    strip_html,
)
from yunxu_monitor.matcher import match_policy
from yunxu_monitor.reporter import generate_markdown_report


def test_strip_html_and_date_parse():
    assert strip_html("<p>台1線替代道路&nbsp;<b>進度超前</b></p>") == "台1線替代道路 進度超前"
    assert parse_gov_date("2026/12/2 下午 03:53:00") == "2026-12-02"
    assert parse_gov_date("2026/1/5 上午 09:00:00") == "2026-01-05"


def test_rule_analyzer_extracts_progress_and_target():
    title = "台1線替代道路第一期工程進度超前"
    body = "新竹縣政府工務處表示，台1線替代道路第一期工程進度達 73.22%，預計 2027 年上半年完工通車。"
    assert extract_progress_pct(body) == 73.22
    assert extract_target_date(body) == "2027年上半年"

    res = analyze_with_rules(title, body)
    assert res.extracted_progress == 73.22
    assert res.extracted_target_date == "2027年上半年"
    assert res.is_milestone is True
    assert res.inferred_stage == "已完工/營運"


def test_gov_news_db_and_anomaly_detection(tmp_path: Path):
    policies = [
        PolicyConfig(
            id="traffic-tai1-alt",
            name="台1線替代道路",
            category="十大交通建設",
            department="工務處",
            keywords=["台1線替代道路"],
        ),
        PolicyConfig(
            id="arrow-science-park-3",
            name="科學園區三期",
            category="五支箭",
            department="產業發展處",
            keywords=["科學園區三期"],
        ),
    ]

    raw_news = {
        "Source": "https://www.hsinchu.gov.tw/News_Content.aspx?n=153&s=999999",
        "title": "台1線替代道路工程進度達 75%",
        "Writer": "工務處",
        "Contact": "工務處 科長",
        "Date": "2026/12/1 上午 10:00:00",
        "Description": "<p>台1線替代道路工程進度達 75%，預計 2027 年上半年完工。</p>",
        "CategoryName": ["工務類"],
    }
    item = normalize_gov_news_item(raw_news, feed_id="hsinchu-news", feed_name="縣府新聞")
    m = match_policy(item["title"], policies, body_text=item["body_text"])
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

    with MonitorDB(tmp_path / "phase2.db") as db:
        db.sync_policies(policies)
        assert db.upsert_gov_news(item) is True
        assert db.upsert_gov_news(item) is False

        # Add 2 failed tenders for traffic-tai1-alt to trigger repeated_failed_bid alert
        for idx in (1, 2):
            db.upsert_tender(
                {
                    "unit_id": "3.76.44",
                    "unit_name": "新竹縣政府",
                    "job_number": f"T115-0{idx}",
                    "filename": f"NAI-0{idx}",
                    "announced_date": "2026-11-20",
                    "tender_type": "無法決標公告",
                    "title": "台1線替代道路標案",
                    "dept_name": "工務處",
                    "policy_id": "traffic-tai1-alt",
                    "matched_keyword": "台1線替代道路",
                    "inferred_stage": "流標卡關",
                }
            )
        db.conn.commit()
        db.refresh_policy_states()

        alerts = detect_anomalies(
            db,
            cfg=AnomalyConfig(stale_days=90, repeated_failed_threshold=2),
            today=date(2026, 12, 2),
        )
        kinds = {a.kind for a in alerts}
        assert "repeated_failed_bid" in kinds
        assert "stale_policy" in kinds
        assert "milestone" in kinds

        report = generate_markdown_report(db, days=30)
        assert "75.0%" in report
        assert "2027年上半年" in report
        assert "連續流標" in report
