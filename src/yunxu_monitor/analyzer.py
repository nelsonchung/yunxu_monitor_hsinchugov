"""Dual-track analyzer: rule-based extractor + optional cloud LLM (Gemini / OpenAI) via httpx."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

_PROGRESS_RE = re.compile(
    r"(?:進度(?:達|超前|突破|約|為|已達|完成)?|完工率(?:達|約)?)\s*([0-9]{1,3}(?:\.[0-9]{1,2})?)\s*[%％]"
)
_TARGET_DATE_RE = re.compile(
    r"(?:預計|預定|力拚|目標)(?:於|在)?\s*((?:20\d{2}|1\d{2})\s*年(?:\s*(?:上半年|下半年|底|第[一二三四1-4]季|\d{1,2}\s*月))?)\s*(?:完工|通車|啟用|招生|完成|改制|開工)"
)

MILESTONE_KEYWORDS = (
    "完工",
    "啟用",
    "通車",
    "動工",
    "開工",
    "決標",
    "都委會通過",
    "大會審議通過",
    "同意備查",
    "首屆招生",
    "正式營運",
)


@dataclass(frozen=True)
class AnalysisResult:
    summary: str
    inferred_stage: str
    extracted_progress: float | None
    extracted_target_date: str | None
    is_milestone: bool
    analyzed_by: str = "rule"


def infer_stage_from_text(title: str, body: str = "") -> str:
    """Infer policy stage from news title and body text."""
    combined = f"{title} {body}"
    if any(k in combined for k in ("完工啟用", "正式營運", "通車", "已完工", "首屆招生")):
        return "已完工/營運"
    if any(k in combined for k in ("開工", "動工", "施工中", "工程進度")):
        return "施工中"
    if any(k in combined for k in ("流標", "無法決標", "廢標")):
        return "流標卡關"
    if any(k in combined for k in ("決標", "發包")):
        return "已決標/執行中"
    if any(k in combined for k in ("招標", "上網公告", "徵求")):
        return "招標中"
    if any(k in combined for k in ("都委會", "審議", "聽證會", "環評", "備查", "基本設計")):
        return "審議/規劃中"
    return "新聞動態"


def extract_progress_pct(text: str) -> float | None:
    m = _PROGRESS_RE.search(text or "")
    if not m:
        return None
    val = float(m.group(1))
    return val if 0.0 <= val <= 100.0 else None


def extract_target_date(text: str) -> str | None:
    m = _TARGET_DATE_RE.search(text or "")
    if not m:
        return None
    return re.sub(r"\s+", "", m.group(1))


def analyze_with_rules(title: str, body_text: str = "") -> AnalysisResult:
    """Zero-dependency rule-based extraction from government news/announcements."""
    combined = f"{title}\n{body_text}"
    stage = infer_stage_from_text(title, body_text)
    progress = extract_progress_pct(combined)
    target_date = extract_target_date(combined)
    is_milestone = any(k in combined for k in MILESTONE_KEYWORDS)

    # First clean sentence from body or fallback to title
    summary = title.strip()
    if body_text:
        first_sentence = re.split(r"[。！？\n]", body_text.strip())[0].strip()
        if len(first_sentence) >= 12:
            summary = first_sentence[:120] + ("…" if len(first_sentence) > 120 else "")

    return AnalysisResult(
        summary=summary,
        inferred_stage=stage,
        extracted_progress=progress,
        extracted_target_date=target_date,
        is_milestone=is_milestone,
        analyzed_by="rule",
    )


def _build_llm_prompt(policy_name: str, title: str, body_text: str) -> str:
    snippet = (body_text or "")[:1500]
    return (
        "你是台灣地方政府施政進度分析師。請閱讀以下新竹縣政府新聞/公告，針對追蹤施政項目回傳嚴格 JSON：\n"
        f"施政項目：{policy_name}\n"
        f"標題：{title}\n"
        f"內文：{snippet}\n\n"
        "請只回傳 JSON 物件，欄位如下：\n"
        '{\n'
        '  "summary": "一句話白話摘要（不超過60字）",\n'
        '  "inferred_stage": "規劃中 | 審議/規劃中 | 招標中 | 流標卡關 | 已決標/執行中 | 施工中 | 已完工/營運 | 新聞動態",\n'
        '  "extracted_progress": 數字或null（例如 73.22）,\n'
        '  "extracted_target_date": "預計完工/達成期程字串或null",\n'
        '  "is_milestone": true或false\n'
        "}"
    )


def _parse_llm_json(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def analyze_with_llm(
    policy_name: str,
    title: str,
    body_text: str = "",
    timeout: float = 25.0,
) -> AnalysisResult | None:
    """Optionally call Gemini or OpenAI-compatible API via httpx. Returns None if no key is configured."""
    gemini_key = os.getenv("GEMINI_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")
    if not gemini_key and not openai_key:
        return None

    prompt = _build_llm_prompt(policy_name, title, body_text)

    if gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        resp = httpx.post(url, params={"key": gemini_key}, json=payload, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    else:
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        payload = {
            "model": model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": prompt}],
        }
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {openai_key}"},
            json=payload,
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        raw_text = data["choices"][0]["message"]["content"]

    parsed = _parse_llm_json(raw_text)
    prog = parsed.get("extracted_progress")
    return AnalysisResult(
        summary=str(parsed.get("summary") or title).strip(),
        inferred_stage=str(parsed.get("inferred_stage") or "新聞動態").strip(),
        extracted_progress=float(prog) if isinstance(prog, (int, float)) else None,
        extracted_target_date=(
            str(parsed["extracted_target_date"]).strip()
            if parsed.get("extracted_target_date")
            else None
        ),
        is_milestone=bool(parsed.get("is_milestone", False)),
        analyzed_by="llm",
    )
