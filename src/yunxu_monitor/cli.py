"""Command-line interface for yunxu-monitor (Phase 1 + Phase 2)."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from yunxu_monitor.analyzer import analyze_with_llm, analyze_with_rules
from yunxu_monitor.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_REPORTS_DIR,
    DEFAULT_SNAPSHOT_DIR,
    load_config,
)
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.gov_news_collector import fetch_gov_news_feed
from yunxu_monitor.matcher import match_policy
from yunxu_monitor.pcc_collector import fetch_unit_tenders
from yunxu_monitor.reporter import generate_markdown_report, send_telegram_summary, write_report


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    snapshot_dir = Path(args.snapshot_dir) if not args.no_snapshot else None

    tenders_fetched = 0
    tenders_new = 0
    tenders_matched = 0
    news_fetched = 0
    news_new = 0
    news_matched = 0

    with MonitorDB(Path(args.db)) as db:
        db.sync_policies(cfg.policies)

        if not args.skip_pcc:
            for unit in cfg.units:
                print(f"[sync:pcc] Fetching unit {unit.id} ({unit.name}), pages={args.pages} ...")
                records, snap_paths = fetch_unit_tenders(
                    api_base=cfg.pcc_api_base,
                    unit_id=unit.id,
                    pages=args.pages,
                    snapshot_dir=snapshot_dir,
                )

                snapshot_id = None
                if snap_paths:
                    snapshot_id = db.record_snapshot(
                        source_type="pcc_listbyunit",
                        source_key=unit.id,
                        file_path=snap_paths[0],
                        record_count=len(records),
                    )

                for rec in records:
                    m = match_policy(rec["title"], cfg.policies, tender_type=rec["tender_type"])
                    rec["policy_id"] = m.policy_id
                    rec["matched_keyword"] = m.matched_keyword
                    rec["inferred_stage"] = m.inferred_stage

                    if db.upsert_tender(rec, snapshot_id=snapshot_id):
                        tenders_new += 1
                    tenders_fetched += 1
                    if m.policy_id is not None:
                        tenders_matched += 1

        if not args.skip_news:
            for feed in cfg.news_feeds:
                print(f"[sync:news] Fetching feed {feed.id} ({feed.name}) ...")
                items, snap_path = fetch_gov_news_feed(
                    feed_id=feed.id,
                    feed_name=feed.name,
                    url=feed.url,
                    snapshot_dir=snapshot_dir,
                )
                snapshot_id = None
                if snap_path is not None:
                    snapshot_id = db.record_snapshot(
                        source_type="gov_news_json",
                        source_key=feed.id,
                        file_path=snap_path,
                        record_count=len(items),
                    )

                for item in items:
                    m = match_policy(item["title"], cfg.policies, body_text=item["body_text"])
                    analysis = analyze_with_rules(item["title"], item["body_text"])
                    item["policy_id"] = m.policy_id
                    item["matched_keyword"] = m.matched_keyword
                    item["inferred_stage"] = analysis.inferred_stage
                    item["extracted_progress"] = analysis.extracted_progress
                    item["extracted_target_date"] = analysis.extracted_target_date
                    item["summary"] = analysis.summary
                    item["is_milestone"] = analysis.is_milestone
                    item["analyzed_by"] = analysis.analyzed_by

                    if db.upsert_gov_news(item, snapshot_id=snapshot_id):
                        news_new += 1
                    news_fetched += 1
                    if m.policy_id is not None:
                        news_matched += 1

        db.conn.commit()
        db.refresh_policy_states()

    print(
        f"[sync] Done. PCC(fetched={tenders_fetched}, new={tenders_new}, matched={tenders_matched}) | "
        f"GovNews(fetched={news_fetched}, new={news_new}, matched={news_matched})."
    )
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    """Run optional cloud LLM analysis on matched gov_news items not yet analyzed by LLM."""
    analyzed = 0
    with MonitorDB(Path(args.db)) as db:
        rows = db.get_news_for_llm_analysis(limit=args.limit)
        if not rows:
            print("[analyze] No pending matched news items to analyze.")
            return 0

        for row in rows:
            res = None
            if args.use_llm:
                try:
                    res = analyze_with_llm(
                        policy_name=row["policy_name"],
                        title=row["title"],
                        body_text=row["body_text"],
                    )
                except Exception as exc:  # noqa: BLE001
                    print(f"[analyze] LLM failed for news #{row['id']}: {exc}; falling back to rules.")

            if res is None:
                res = analyze_with_rules(row["title"], row["body_text"])

            db.update_news_analysis(
                news_id=row["id"],
                summary=res.summary,
                inferred_stage=res.inferred_stage,
                extracted_progress=res.extracted_progress,
                extracted_target_date=res.extracted_target_date,
                is_milestone=res.is_milestone,
                analyzed_by=res.analyzed_by,
            )
            analyzed += 1

        db.conn.commit()
        db.refresh_policy_states()

    print(f"[analyze] Completed analysis on {analyzed} matched news item(s).")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    with MonitorDB(Path(args.db)) as db:
        content = generate_markdown_report(db, days=args.days, anomaly_cfg=cfg.anomaly)
        output_path = (
            Path(args.output)
            if args.output
            else Path(DEFAULT_REPORTS_DIR) / f"{date.today().isoformat()}.md"
        )
        write_report(content, output_path)
        print(f"[report] Written to {output_path}")

        if args.notify_telegram:
            sent = send_telegram_summary(db, days=args.days)
            if sent:
                print("[report] Telegram notification sent.")
            else:
                print("[report] Skipped Telegram (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set).")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    with MonitorDB(Path(args.db)) as db:
        stats = db.get_summary_stats()
        print("=== Yunxu Monitor Status ===")
        print(f"Total tenders   : {stats['total_tenders']} (matched: {stats['matched_tenders']}, failed: {stats['failed_tenders']})")
        print(f"Total gov news  : {stats['total_news']} (matched: {stats['matched_news']})")
        print(f"Watched policies: {stats['total_policies']} (active: {stats['active_policies']})")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from yunxu_monitor.web import create_app

    app = create_app(
        db_path=Path(args.db),
        config_path=Path(args.config),
        snapshot_dir=Path(args.snapshot_dir),
    )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yunxu-monitor",
        description="Hsinchu County Government policy progress monitor",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to watchlist.yaml")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to SQLite database")

    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Fetch latest tenders & gov news and update SQLite")
    p_sync.add_argument("--pages", type=int, default=1, help="Number of PCC API pages per unit")
    p_sync.add_argument("--snapshot-dir", default=str(DEFAULT_SNAPSHOT_DIR), help="Snapshot output directory")
    p_sync.add_argument("--no-snapshot", action="store_true", help="Disable raw JSON snapshot saving")
    p_sync.add_argument("--skip-pcc", action="store_true", help="Skip PCC tender sync")
    p_sync.add_argument("--skip-news", action="store_true", help="Skip Hsinchu Gov news sync")
    p_sync.set_defaults(func=cmd_sync)

    p_analyze = sub.add_parser("analyze", help="Analyze matched gov news with rules or optional LLM")
    p_analyze.add_argument("--use-llm", action="store_true", help="Use GEMINI_API_KEY / OPENAI_API_KEY if set")
    p_analyze.add_argument("--limit", type=int, default=20, help="Max news items to analyze per run")
    p_analyze.set_defaults(func=cmd_analyze)

    p_report = sub.add_parser("report", help="Generate Markdown progress report")
    p_report.add_argument("--days", type=int, default=30, help="Lookback window in days")
    p_report.add_argument("--output", default=None, help="Output Markdown path")
    p_report.add_argument("--notify-telegram", action="store_true", help="Send summary via Telegram Bot")
    p_report.set_defaults(func=cmd_report)

    p_status = sub.add_parser("status", help="Show database summary counts")
    p_status.set_defaults(func=cmd_status)

    p_serve = sub.add_parser("serve", help="Run FastAPI web dashboard")
    p_serve.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    p_serve.add_argument("--snapshot-dir", default=str(DEFAULT_SNAPSHOT_DIR), help="Snapshot directory for /api/sync")
    p_serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
