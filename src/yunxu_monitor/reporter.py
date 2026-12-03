"""Markdown progress report generator and optional Telegram notifier (Phase 2)."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import httpx

from yunxu_monitor.anomaly import detect_anomalies
from yunxu_monitor.config import AnomalyConfig
from yunxu_monitor.db import MonitorDB


def generate_markdown_report(
    db: MonitorDB,
    days: int = 30,
    anomaly_cfg: AnomalyConfig | None = None,
) -> str:
    """Build a multi-source Markdown progress report from the SQLite database."""
    today = date.today()
    since_date = (today - timedelta(days=days)).isoformat() if days > 0 else None

    stats = db.get_summary_stats()
    policies = db.get_policies_with_counts()
    recent_news = db.get_recent_matched_news(since_date=since_date, limit=30)
    recent_matched = db.get_recent_matched_tenders(since_date=since_date, limit=50)
    failed_tenders = db.get_failed_tenders(since_date=since_date, limit=20)
    alerts = detect_anomalies(db, cfg=anomaly_cfg, today=today)

    high_alerts = [a for a in alerts if a.severity == "HIGH"]
    medium_alerts = [a for a in alerts if a.severity == "MEDIUM"]
    milestones = [a for a in alerts if a.kind == "milestone"]

    lines: list[str] = [
        f"# 新竹縣政府施政進度追蹤報告（{today.isoformat()}）",
        "",
        f"> 統計區間：近 {days} 天（自 {since_date} 起）｜資料來源：政府採購標案 API + 新竹縣政府 OpenData 新聞與公告",
        "",
        "## 一、總覽指標",
        "",
        f"- **累計收錄標案公告**：{stats['total_tenders']} 筆（命中追蹤施政：{stats['matched_tenders']} 筆）",
        f"- **累計收錄縣府新聞／公告**：{stats['total_news']} 筆（命中追蹤施政：{stats['matched_news']} 筆）",
        f"- **追蹤施政項目**：{stats['total_policies']} 項（其中 {stats['active_policies']} 項有公開進度紀錄）",
        f"- **異常告警**：高風險（連續流標）{len(high_alerts)} 項｜停滯／無紀錄 {len(medium_alerts)} 項｜近期里程碑 {len(milestones)} 項",
        "",
        "## 二、追蹤施政狀態總表",
        "",
        "| 分類 | 施政項目 | 主責局處 | 最新推斷階段 | 進度 / 期程 | 標案 | 新聞 | 流標 | 最後更新日 |",
        "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for p in policies:
        last_dt = p["last_event_at"] or "—"
        failed_cnt = p["failed_count"] or 0
        prog_parts = []
        if p["progress_pct"] is not None:
            prog_parts.append(f"{p['progress_pct']:.1f}%")
        if p["target_date"]:
            prog_parts.append(str(p["target_date"]))
        prog_cell = " / ".join(prog_parts) if prog_parts else "—"

        lines.append(
            f"| {p['category']} | {p['name']} | {p['department']} | {p['stage']} "
            f"| {prog_cell} | {p['tender_count']} | {p['news_count']} | {failed_cnt} | {last_dt} |"
        )

    lines.extend(["", "## 三、異常告警與重要里程碑", ""])
    if not high_alerts and not milestones:
        lines.append("*(無高風險告警或近期新聞里程碑)*")
    else:
        for a in high_alerts:
            lines.append(f"- 🔴 **[連續流標]** `{a.policy_name}`：{a.message}")
        for m in milestones:
            lines.append(f"- 🟢 **[里程碑]** `{m.policy_name}`：{m.message}")

    if medium_alerts:
        lines.append("")
        lines.append("<details><summary>🟡 檢視停滯／尚無紀錄之追蹤項目（" + str(len(medium_alerts)) + " 項）</summary>")
        lines.append("")
        for a in medium_alerts:
            lines.append(f"- `{a.policy_name}`：{a.message}")
        lines.append("")
        lines.append("</details>")

    lines.extend([
        "",
        f"## 四、近 {days} 天命中追蹤施政之縣府新聞／公告",
        "",
    ])
    if not recent_news:
        lines.append("*(此期間內無新增命中追蹤清單的縣府新聞或一般公告)*")
    else:
        lines.extend([
            "| 發布日期 | 對應施政 | 階段 | 來源 | 標題與摘要 | 命中關鍵字 |",
            "| :---: | :--- | :--- | :--- | :--- | :--- |",
        ])
        for row in recent_news:
            title_link = f"[{row['title']}]({row['source_url']})" if row["source_url"] else row["title"]
            summary_note = f"<br><sub>{row['summary']}</sub>" if row["summary"] and row["summary"] != row["title"] else ""
            lines.append(
                f"| {row['published_date']} | {row['policy_name']} | {row['inferred_stage'] or '—'} "
                f"| {row['feed_name'] or row['feed_id']} | {title_link}{summary_note} | `{row['matched_keyword']}` |"
            )

    lines.extend([
        "",
        f"## 五、近 {days} 天命中追蹤施政之標案動態",
        "",
    ])
    if not recent_matched:
        lines.append("*(此期間內無新增命中追蹤清單的標案公告)*")
    else:
        lines.extend([
            "| 公告日期 | 對應施政 | 類型 | 承辦單位 | 標案名稱 | 命中關鍵字 |",
            "| :---: | :--- | :--- | :--- | :--- | :--- |",
        ])
        for row in recent_matched:
            title_cell = (
                f"[{row['title']}]({row['source_url']})"
                if row["source_url"]
                else row["title"]
            )
            lines.append(
                f"| {row['announced_date']} | {row['policy_name']} | {row['tender_type']} "
                f"| {row['dept_name'] or '—'} | {title_cell} | `{row['matched_keyword']}` |"
            )

    lines.extend([
        "",
        f"## 六、近 {days} 天無法決標（流標）公告",
        "",
    ])
    if not failed_tenders:
        lines.append("*(此期間內無無法決標公告)*")
    else:
        lines.extend([
            "| 公告日期 | 對應施政 | 承辦單位 | 標案名稱 |",
            "| :---: | :--- | :--- | :--- |",
        ])
        for row in failed_tenders:
            policy_label = row["policy_name"] or "*(未歸類)*"
            title_cell = (
                f"[{row['title']}]({row['source_url']})"
                if row["source_url"]
                else row["title"]
            )
            lines.append(
                f"| {row['announced_date']} | {policy_label} | {row['dept_name'] or '—'} | {title_cell} |"
            )

    lines.append("")
    return "\n".join(lines)


def write_report(content: str, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def send_telegram_summary(db: MonitorDB, days: int = 7) -> bool:
    """Send a concise progress summary via Telegram Bot if env vars are configured."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False

    today = date.today()
    since_date = (today - timedelta(days=days)).isoformat()
    stats = db.get_summary_stats()
    recent_tenders = db.get_recent_matched_tenders(since_date=since_date, limit=6)
    recent_news = db.get_recent_matched_news(since_date=since_date, limit=5)

    msg_lines = [
        f"📊 新竹縣施政追蹤摘要 ({today.isoformat()})",
        f"標案：{stats['total_tenders']}（命中 {stats['matched_tenders']}）｜縣府新聞：{stats['total_news']}（命中 {stats['matched_news']}）",
        "",
        f"近 {days} 天重點動態：",
    ]
    for n in recent_news:
        msg_lines.append(f"• [新聞 {n['published_date']}] {n['policy_name']}：{n['title']}")
    for r in recent_tenders:
        msg_lines.append(f"• [標案 {r['announced_date']}] {r['policy_name']} ({r['tender_type']})：{r['title']}")
    if not recent_news and not recent_tenders:
        msg_lines.append("（無新增命中動態）")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = httpx.post(url, json={"chat_id": chat_id, "text": "\n".join(msg_lines)}, timeout=15.0)
    resp.raise_for_status()
    return True
