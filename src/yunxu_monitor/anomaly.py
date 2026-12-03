"""Automated anomaly detection and milestone tracking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from yunxu_monitor.config import AnomalyConfig
from yunxu_monitor.db import MonitorDB


@dataclass(frozen=True)
class AlertItem:
    kind: str  # "repeated_failed_bid" | "stale_policy" | "milestone"
    severity: str  # "HIGH" | "MEDIUM" | "INFO"
    policy_id: str
    policy_name: str
    message: str


def detect_anomalies(
    db: MonitorDB,
    cfg: AnomalyConfig | None = None,
    today: date | None = None,
) -> list[AlertItem]:
    """Scan database for repeated failed bids, stale policies, and recent milestones."""
    cfg = cfg or AnomalyConfig()
    ref_date = today or date.today()
    stale_cutoff = (ref_date - timedelta(days=cfg.stale_days)).isoformat()
    milestone_cutoff = (ref_date - timedelta(days=30)).isoformat()

    alerts: list[AlertItem] = []

    for p in db.get_policies_with_counts():
        failed_cnt = int(p["failed_count"] or 0)
        if failed_cnt >= cfg.repeated_failed_threshold:
            alerts.append(
                AlertItem(
                    kind="repeated_failed_bid",
                    severity="HIGH",
                    policy_id=p["id"],
                    policy_name=p["name"],
                    message=f"累計出現 {failed_cnt} 次「無法決標（流標）」公告，建議檢視招標條件或預算。",
                )
            )

        last_dt = p["last_event_at"]
        if not last_dt:
            alerts.append(
                AlertItem(
                    kind="stale_policy",
                    severity="MEDIUM",
                    policy_id=p["id"],
                    policy_name=p["name"],
                    message="目前資料庫尚無任何關聯標案或新聞紀錄（可能屬中央審議中或由二級機關發包）。",
                )
            )
        elif last_dt < stale_cutoff:
            alerts.append(
                AlertItem(
                    kind="stale_policy",
                    severity="MEDIUM",
                    policy_id=p["id"],
                    policy_name=p["name"],
                    message=f"已超過 {cfg.stale_days} 天無新動態（最後更新：{last_dt}）。",
                )
            )

    # Recent milestone news
    for n in db.get_recent_matched_news(since_date=milestone_cutoff, limit=20):
        if n["is_milestone"]:
            alerts.append(
                AlertItem(
                    kind="milestone",
                    severity="INFO",
                    policy_id=n["policy_id"],
                    policy_name=n["policy_name"],
                    message=f"[{n['published_date']}] 縣府新聞里程碑：{n['title']}",
                )
            )

    return alerts
