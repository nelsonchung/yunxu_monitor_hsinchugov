"""Collector for Hsinchu County Government official OpenData JSON news & announcements."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "yunxu-monitor-hsinchugov/0.2 (+https://github.com/nelsonchung/yunxu_monitor_hsinchugov)"

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})")


def strip_html(raw_html: str) -> str:
    """Convert HTML snippet from OpenData Description into clean plain text."""
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = _TAG_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text)
    return text.strip()


def parse_gov_date(raw_date: str | None) -> str:
    """Parse Hsinchu Gov date like '2026/12/2 下午 03:53:00' into ISO 'YYYY-MM-DD'."""
    if not raw_date:
        return ""
    m = _DATE_RE.search(str(raw_date))
    if not m:
        return str(raw_date).strip()[:10]
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{year:04d}-{month:02d}-{day:02d}"


def normalize_gov_news_item(
    raw: dict[str, Any],
    feed_id: str,
    feed_name: str = "",
) -> dict[str, Any]:
    """Normalize a single record from hsinchu.gov.tw OpenData JSON feed."""
    categories = raw.get("CategoryName") or []
    if isinstance(categories, str):
        categories = [categories]

    return {
        "feed_id": feed_id,
        "feed_name": feed_name,
        "source_url": str(raw.get("Source") or raw.get("Link") or "").strip(),
        "published_date": parse_gov_date(raw.get("Date")),
        "title": str(raw.get("title") or "").strip(),
        "writer": str(raw.get("Writer") or "").strip(),
        "contact": str(raw.get("Contact") or "").strip(),
        "categories": [str(c) for c in categories if c],
        "body_text": strip_html(str(raw.get("Description") or "")),
    }


def fetch_gov_news_feed(
    feed_id: str,
    feed_name: str,
    url: str,
    snapshot_dir: Path | None = None,
    timeout: float = 20.0,
) -> tuple[list[dict[str, Any]], Path | None]:
    """Fetch a Hsinchu County Gov JSON OpenData feed and optionally save a raw snapshot."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap_path: Path | None = None

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        payload = resp.json()

    if snapshot_dir is not None:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        snap_path = snapshot_dir / f"govnews_{feed_id}_{timestamp}.json"
        snap_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    items = payload if isinstance(payload, list) else []
    normalized: list[dict[str, Any]] = []
    for raw in items:
        rec = normalize_gov_news_item(raw, feed_id=feed_id, feed_name=feed_name)
        if rec["source_url"] and rec["title"]:
            normalized.append(rec)

    return normalized, snap_path
