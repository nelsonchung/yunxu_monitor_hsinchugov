"""Markdown progress report generator and optional Telegram notifier."""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import httpx

from yunxu_monitor.db import MonitorDB


def generate_markdown_report(db: MonitorDB, days: int = 30) -> str:
    """Build a Markdown progress report from the SQLite database."""
    today = date.today()
    since_date = (today - timedelta(days=days)).isoformat() if days > 0 else None

    stats = db.get_summary_stats()
    policies = db.get_policies_with_counts()
    recent_matched = db.get_recent_matched_tenders(since_date=since_date, limit=50)
    failed_tenders = db.get_failed_tenders(since_date=since_date, limit=20)

    lines: list[str] = [
        f"# 新竹縣政府施政進度追蹤報告（{today.isoformat()}）",
        "",
        f"> 統計區間：近 {days} 天（自 {since_date} 起）｜資料來源：政府採購標案 API (`pcc-api.openfun.app`)",
        "",
        "## 一、總覽指標",
        "",
        f"- **累計收錄標案公告**：{stats['total_tenders']} 筆",
        f"- **命中追蹤施政之標案**：{stats['matched_tenders']} 筆",
        f"- **追蹤施政項目**：{stats['total_policies']} 項（其中 {stats['active_policies']} 項有標案紀錄）",
        f"- **無法決標（流標）公告總數**：{stats['failed_tenders']} 筆",
        "",
        "## 二、追蹤施政狀態總表",
        "",
        "| 分類 | 施政項目 | 主責局處 | 最新推斷階段 | 關聯標案數 | 流標數 | 最後更新日 |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: |",
    ]

    for p in policies:
        last_dt = p["last_event_at"] or "—"
        failed_cnt = p["failed_count"] or 0
        lines.append(
            f"| {p['category']} | {p['name']} | {p['department']} | {p['stage']} "
            f"| {p['tender_count']} | {failed_cnt} | {last_dt} |"
        )

    lines.extend([
        "",
        f"## 三、近 {days} 天命中追蹤施政之標案動態",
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
        f"## 四、異常告警：近 {days} 天無法決標（流標）公告",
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
    recent = db.get_recent_matched_tenders(since_date=since_date, limit=10)

    msg_lines = [
        f"📊 新竹縣施政追蹤摘要 ({today.isoformat()})",
        f"累計標案：{stats['total_tenders']}｜命中施政：{stats['matched_tenders']}｜流標：{stats['failed_tenders']}",
        "",
        f"近 {days} 天重點動態：",
    ]
    if not recent:
        msg_lines.append("（無新增命中標案）")
    else:
        for r in recent:
            msg_lines.append(f"• [{r['announced_date']}] {r['policy_name']} ({r['tender_type']})：{r['title']}")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = httpx.post(url, json={"chat_id": chat_id, "text": "\n".join(msg_lines)}, timeout=15.0)
    resp.raise_for_status()
    return True
