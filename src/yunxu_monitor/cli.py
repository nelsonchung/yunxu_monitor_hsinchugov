"""Command-line interface for yunxu-monitor."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from yunxu_monitor.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_DB_PATH,
    DEFAULT_REPORTS_DIR,
    DEFAULT_SNAPSHOT_DIR,
    load_config,
)
from yunxu_monitor.db import MonitorDB
from yunxu_monitor.matcher import match_policy
from yunxu_monitor.pcc_collector import fetch_unit_tenders
from yunxu_monitor.reporter import generate_markdown_report, send_telegram_summary, write_report


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config))
    snapshot_dir = Path(args.snapshot_dir) if not args.no_snapshot else None

    total_fetched = 0
    total_new = 0
    total_matched = 0

    with MonitorDB(Path(args.db)) as db:
        db.sync_policies(cfg.policies)

        for unit in cfg.units:
            print(f"[sync] Fetching unit {unit.id} ({unit.name}), pages={args.pages} ...")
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

                is_new = db.upsert_tender(rec, snapshot_id=snapshot_id)
                total_fetched += 1
                if is_new:
                    total_new += 1
                if m.policy_id is not None:
                    total_matched += 1

        db.conn.commit()
        db.refresh_policy_states()

    print(
        f"[sync] Done. Fetched={total_fetched}, Newly inserted={total_new}, "
        f"Matched watched policies={total_matched}."
    )
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    with MonitorDB(Path(args.db)) as db:
        content = generate_markdown_report(db, days=args.days)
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
        print(f"Total tenders   : {stats['total_tenders']}")
        print(f"Matched tenders : {stats['matched_tenders']}")
        print(f"Failed tenders  : {stats['failed_tenders']}")
        print(f"Watched policies: {stats['total_policies']} (active: {stats['active_policies']})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yunxu-monitor",
        description="Hsinchu County Government policy progress monitor",
    )
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to watchlist.yaml")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to SQLite database")

    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Fetch latest tenders and update SQLite")
    p_sync.add_argument("--pages", type=int, default=1, help="Number of API pages per unit")
    p_sync.add_argument("--snapshot-dir", default=str(DEFAULT_SNAPSHOT_DIR), help="Snapshot output directory")
    p_sync.add_argument("--no-snapshot", action="store_true", help="Disable raw JSON snapshot saving")
    p_sync.set_defaults(func=cmd_sync)

    p_report = sub.add_parser("report", help="Generate Markdown progress report")
    p_report.add_argument("--days", type=int, default=30, help="Lookback window in days")
    p_report.add_argument("--output", default=None, help="Output Markdown path")
    p_report.add_argument("--notify-telegram", action="store_true", help="Send summary via Telegram Bot")
    p_report.set_defaults(func=cmd_report)

    p_status = sub.add_parser("status", help="Show database summary counts")
    p_status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
