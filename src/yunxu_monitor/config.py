"""Configuration loader for watchlist.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path("config/watchlist.yaml")
DEFAULT_DB_PATH = Path("data/monitor.db")
DEFAULT_SNAPSHOT_DIR = Path("data/snapshots")
DEFAULT_REPORTS_DIR = Path("reports")


@dataclass(frozen=True)
class UnitConfig:
    id: str
    name: str


@dataclass(frozen=True)
class NewsFeedConfig:
    id: str
    name: str
    url: str


@dataclass(frozen=True)
class AnomalyConfig:
    stale_days: int = 90
    repeated_failed_threshold: int = 2


@dataclass(frozen=True)
class PolicyConfig:
    id: str
    name: str
    category: str
    department: str
    keywords: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AppConfig:
    pcc_api_base: str
    units: list[UnitConfig]
    news_feeds: list[NewsFeedConfig]
    anomaly: AnomalyConfig
    policies: list[PolicyConfig]


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    """Load watchlist configuration from a YAML file."""
    with path.open("r", encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    pcc_section = raw.get("pcc", {})
    api_base = str(pcc_section.get("api_base", "https://pcc-api.openfun.app/api")).rstrip("/")

    units = [
        UnitConfig(id=str(item["id"]), name=str(item.get("name", item["id"])))
        for item in pcc_section.get("unit_ids", [])
    ]

    news_section = raw.get("gov_news", {})
    news_feeds = [
        NewsFeedConfig(
            id=str(item["id"]),
            name=str(item.get("name", item["id"])),
            url=str(item["url"]),
        )
        for item in news_section.get("feeds", [])
    ]

    anomaly_section = raw.get("anomaly", {})
    anomaly = AnomalyConfig(
        stale_days=int(anomaly_section.get("stale_days", 90)),
        repeated_failed_threshold=int(anomaly_section.get("repeated_failed_threshold", 2)),
    )

    policies = [
        PolicyConfig(
            id=str(item["id"]),
            name=str(item["name"]),
            category=str(item.get("category", "未分類")),
            department=str(item.get("department", "")),
            keywords=[str(k) for k in item.get("keywords", [])],
        )
        for item in raw.get("policies", [])
    ]

    return AppConfig(
        pcc_api_base=api_base,
        units=units,
        news_feeds=news_feeds,
        anomaly=anomaly,
        policies=policies,
    )
