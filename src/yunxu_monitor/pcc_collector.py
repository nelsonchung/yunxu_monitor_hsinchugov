"""Collector for Taiwan government procurement tenders via pcc-api.openfun.app."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "yunxu-monitor-hsinchugov/0.1 (+https://github.com/nelsonchung/yunxu_monitor_hsinchugov)"


def format_pcc_date(raw_date: int | str | None) -> str:
    """Convert PCC integer date (e.g. 20261202) to ISO YYYY-MM-DD."""
    if raw_date is None:
        return ""
    s = str(raw_date).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
    return s


def normalize_pcc_record(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a single record from pcc-api.openfun.app listbyunit response."""
    brief = raw.get("brief") or {}
    companies_block = brief.get("companies") or {}
    company_names = companies_block.get("names") or []

    return {
        "unit_id": str(raw.get("unit_id", "")),
        "unit_name": str(raw.get("unit_name", "")),
        "job_number": str(raw.get("job_number", "")),
        "filename": str(raw.get("filename", "")),
        "announced_date": format_pcc_date(raw.get("date")),
        "tender_type": str(brief.get("type", "")),
        "title": str(brief.get("title", "")),
        "dept_name": str(raw.get("dept_name") or ""),
        "budget_amount": raw.get("budget_amount"),
        "award_amount": raw.get("award_amount"),
        "companies": [str(c) for c in company_names],
        "source_url": str(raw.get("source_url") or ""),
        "tender_api_url": str(raw.get("tender_api_url") or ""),
    }


def fetch_unit_tenders(
    api_base: str,
    unit_id: str,
    pages: int = 1,
    snapshot_dir: Path | None = None,
    timeout: float = 20.0,
) -> tuple[list[dict[str, Any]], list[Path]]:
    """Fetch tender listings for a given unit_id from pcc-api.openfun.app.

    Returns (normalized_records, saved_snapshot_paths).
    """
    records: list[dict[str, Any]] = []
    snapshot_paths: list[Path] = []
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if snapshot_dir is not None:
        snapshot_dir.mkdir(parents=True, exist_ok=True)

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout) as client:
        for page in range(1, max(1, pages) + 1):
            url = f"{api_base}/listbyunit"
            resp = client.get(url, params={"unit_id": unit_id, "page": page})
            resp.raise_for_status()
            payload = resp.json()

            if snapshot_dir is not None:
                snap_file = snapshot_dir / f"pcc_{unit_id}_p{page}_{timestamp}.json"
                snap_file.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                snapshot_paths.append(snap_file)

            page_records = payload.get("records") or []
            for item in page_records:
                records.append(normalize_pcc_record(item))

            total_pages = int(payload.get("total_page") or 1)
            if page >= total_pages:
                break

    return records, snapshot_paths
