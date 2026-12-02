"""Unit tests for Phase 1 components (matcher, pcc_collector, db, reporter)."""

from pathlib import Path

from yunxu_monitor.config import PolicyConfig
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.matcher import infer_stage_from_tender_type, match_policy
from yunxu_monitor.pcc_collector import format_pcc_date, normalize_pcc_record
from yunxu_monitor.reporter import generate_markdown_report


def test_format_pcc_date():
    assert format_pcc_date(20261202) == "2026-12-02"
    assert format_pcc_date("20260105") == "2026-01-05"
    assert format_pcc_date(None) == ""


def test_infer_stage():
    assert infer_stage_from_tender_type("無法決標公告") == "流標卡關"
    assert infer_stage_from_tender_type("決標公告") == "已決標/執行中"
    assert infer_stage_from_tender_type("公開招標公告") == "招標中"
    assert infer_stage_from_tender_type("更正公告") == "招標變更"


def test_match_policy_case_insensitive():
    policies = [
        PolicyConfig(
            id="arrow-ai-park",
            name="AI 智慧園區",
            category="五支箭",
            department="產業發展處",
            keywords=["AI智慧園區", "智慧園區"],
        ),
        PolicyConfig(
            id="traffic-tai1-alt",
            name="台1線替代道路",
            category="十大交通建設",
            department="工務處",
            keywords=["台1線替代道路"],
        ),
    ]

    res1 = match_policy("115年度ai智慧園區景觀維護工程", policies, "決標公告")
    assert res1.policy_id == "arrow-ai-park"
    assert res1.matched_keyword == "AI智慧園區"
    assert res1.inferred_stage == "已決標/執行中"

    res2 = match_policy("一般辦公文具採購案", policies, "公開招標公告")
    assert res2.policy_id is None
    assert res2.inferred_stage == "招標中"


def test_normalize_and_db_roundtrip(tmp_path: Path):
    raw = {
        "date": 20261202,
        "filename": "NAI-1-71349925",
        "brief": {
            "type": "無法決標公告",
            "title": "115年新竹縣新豐鄉紅樹林與姜厝聚落步道串連暨入口環境營造計畫",
            "companies": {"names": []},
        },
        "job_number": "T115-B03",
        "dept_name": "交通處",
        "award_amount": None,
        "budget_amount": 5000000,
        "unit_id": "3.76.44",
        "unit_name": "新竹縣政府",
        "source_url": "https://web.pcc.gov.tw/example",
        "tender_api_url": "http://pcc-api.openfun.app/api/tender?unit_id=3.76.44&job_number=T115-B03",
    }

    rec = normalize_pcc_record(raw)
    assert rec["announced_date"] == "2026-12-02"
    assert rec["budget_amount"] == 5000000

    policies = [
        PolicyConfig(
            id="civic-parks-pedestrian",
            name="共融公園與人行安全改善",
            category="民生建設",
            department="工務處",
            keywords=["步道串連", "人行安全"],
        )
    ]

    m = match_policy(rec["title"], policies, rec["tender_type"])
    rec["policy_id"] = m.policy_id
    rec["matched_keyword"] = m.matched_keyword
    rec["inferred_stage"] = m.inferred_stage

    db_path = tmp_path / "test.db"
    with MonitorDB(db_path) as db:
        db.sync_policies(policies)
        assert db.upsert_tender(rec) is True
        # Second upsert should be deduplicated
        assert db.upsert_tender(rec) is False
        db.conn.commit()
        db.refresh_policy_states()

        stats = db.get_summary_stats()
        assert stats["total_tenders"] == 1
        assert stats["matched_tenders"] == 1
        assert stats["failed_tenders"] == 1
        assert stats["active_policies"] == 1

        report = generate_markdown_report(db, days=30)
        assert "共融公園與人行安全改善" in report
        assert "步道串連" in report
        assert "無法決標" in report
