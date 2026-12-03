"""Keyword matcher and tender stage inference."""

from __future__ import annotations

from dataclasses import dataclass

from yunxu_monitor.config import PolicyConfig


@dataclass(frozen=True)
class MatchResult:
    policy_id: str | None
    matched_keyword: str | None
    inferred_stage: str


def infer_stage_from_tender_type(tender_type: str) -> str:
    """Map PCC tender announcement type to a human-readable progress stage."""
    t = tender_type or ""
    if "無法決標" in t or "廢標" in t:
        return "流標卡關"
    if "決標" in t:
        return "已決標/執行中"
    if "更正" in t:
        return "招標變更"
    if "招標" in t or "徵求" in t or "閱覽" in t:
        return "招標中"
    return "公告更新"


def match_policy(
    title: str,
    policies: list[PolicyConfig],
    tender_type: str = "",
    body_text: str = "",
) -> MatchResult:
    """Match a tender/news title (and optional body) against policy watchlist keywords."""
    normalized_title = (title or "").lower()
    normalized_body = (body_text or "").lower()
    stage = infer_stage_from_tender_type(tender_type) if tender_type else "新聞動態"

    # Priority 1: match in title
    for policy in policies:
        for kw in policy.keywords:
            if kw and kw.lower() in normalized_title:
                return MatchResult(
                    policy_id=policy.id,
                    matched_keyword=kw,
                    inferred_stage=stage,
                )

    # Priority 2: match in body_text (for government press releases / announcements)
    if normalized_body:
        for policy in policies:
            for kw in policy.keywords:
                if kw and kw.lower() in normalized_body:
                    return MatchResult(
                        policy_id=policy.id,
                        matched_keyword=kw,
                        inferred_stage=stage,
                    )

    return MatchResult(policy_id=None, matched_keyword=None, inferred_stage=stage)
