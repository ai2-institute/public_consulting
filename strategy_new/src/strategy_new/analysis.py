"""Explicitly authorized impact and discourse analysis via a loopback model server."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from . import db


DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"
MAX_SOURCE_CHARS = 500_000


def _local_base_url() -> str:
    value = os.environ.get("STRATEGY_LOCAL_MODEL_URL", DEFAULT_BASE_URL).rstrip("/")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("AI анализът е ограничен до локален сървър на този компютър.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise RuntimeError("Адресът на локалния AI сървър е невалиден.")
    return value


def _request(url: str, payload: dict[str, Any] | None = None, timeout: int = 180) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    try:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
                return None

        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, ConnectionRefusedError):
            raise RuntimeError("Локалният AI сървър не отговаря. Стартирай Local Server в LM Studio и опитай отново.") from error
        raise RuntimeError(f"Неуспешна връзка с локалния AI сървър: {reason}") from error
    except (TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError("Локалният AI не върна валиден отговор в рамките на времето за изчакване.") from error


def _source_bundle(consultation_id: str) -> dict[str, Any]:
    source = db.get_analysis_input(consultation_id)
    if not source:
        raise RuntimeError("Локалните данни за консултацията липсват.")
    consultation = source["consultation"]
    comments = source["comments"]
    documents = source["documents"]
    bundle = {
        "consultation": consultation,
        "documents": [
            {key: doc.get(key) for key in ("title", "version_label", "mime_type", "sha256", "extracted_text", "extraction_status", "source_url")}
            for doc in documents
        ],
        "comments": comments,
        "data_gaps": {
            "comments_reported_by_source": consultation.get("comment_count", 0),
            "comments_saved_locally": len(comments),
            "documents_saved_locally": len(documents),
            "documents_without_extracted_text": sum(not doc.get("extracted_text") for doc in documents),
        },
    }
    serialized = json.dumps(bundle, ensure_ascii=False)
    if len(serialized) > MAX_SOURCE_CHARS:
        raise RuntimeError("Пакетът с локални данни надхвърля 500 000 знака. Обнови или ограничи материалите и опитай отново.")
    return bundle


def _parse_content(content: str) -> dict[str, Any]:
    cleaned = content.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < start:
        raise RuntimeError("Моделът не върна JSON обект. Опитай с модел, който следва структурирани инструкции.")
    parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise RuntimeError("Моделът върна неочакван формат на анализа.")
    return parsed


def _calculate_frame_shift(result: dict[str, Any]) -> None:
    """Compute the exploratory 0–100 frame shift from model-proposed dimensions."""
    analysis = result.get("deformation_analysis")
    if not isinstance(analysis, dict):
        return
    dimensions = analysis.get("dimensions")
    if not isinstance(dimensions, list):
        analysis["dimensions"] = []
        analysis["overall_shift"] = None
        analysis["comparable_dimensions"] = 0
        return
    shifts: list[float] = []
    for dimension in dimensions:
        if not isinstance(dimension, dict):
            continue
        try:
            proposal = float(dimension["proposal_frame"])
            comments = float(dimension["comment_frame"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (0 <= proposal <= 5 and 0 <= comments <= 5):
            continue
        delta = comments - proposal
        dimension["delta"] = round(delta, 2)
        shifts.append(abs(delta) / 5 * 100)
    analysis["overall_shift"] = round(sum(shifts) / len(shifts), 1) if shifts else None
    analysis["comparable_dimensions"] = len(shifts)
    analysis["index_formula"] = "mean(abs(comment_frame - proposal_frame) / 5) * 100 over dimensions with valid 0–5 scores"


def _markdown(result: dict[str, Any], run_id: int, model_id: str) -> str:
    lines = [
        f"# Локален AI анализ · изпълнение {run_id}",
        "",
        f"Модел: `{model_id}`",
        "",
        "> Работен анализ. Проверявай твърденията по цитираните локални източници; моделът не замества експертна оценка.",
        "",
        "```json",
        json.dumps(result, ensure_ascii=False, indent=2),
        "```",
        "",
    ]
    return "\n".join(lines)


def run_local_analysis(run_id: int, consultation_id: str) -> None:
    try:
        base_url = _local_base_url()
        bundle = _source_bundle(consultation_id)
        models = _request(f"{base_url}/models", timeout=8).get("data", [])
        if not models:
            raise RuntimeError("LM Studio не показва зареден модел. Зареди локален модел и опитай отново.")
        model_id = str(models[0].get("id", ""))
        if not model_id:
            raise RuntimeError("Локалният сървър не съобщи идентификатор на модела.")
        system_prompt = """Ти си аналитичен помощник за оценка на въздействието и промени в обществените дебати. Използвай само данните в предоставения JSON. Не измисляй факти. Разграничавай доказателство, интерпретация и неизвестно. Всяка теза да сочи източник с document title/version или comment id; ако няма опора, отбележи липсата. Отговори само с валиден JSON на български със следните ключове:
{"executive_summary":"...","impact_assessment":{"problem":"...","affected_groups":[{"name":"...","direction":"positive|negative|mixed|unclear","weight":-5,"evidence":["..."],"confidence":"low|medium|high"}],"alternatives":[],"benefits":[],"costs_and_risks":[],"indicators":[],"uncertainties":[]},"tags":[{"tag":"...","weight":-5,"meaning":"...","evidence":["..."],"confidence":"low|medium|high"}],"comments":[{"comment_id":"...","stance":"support|oppose|mixed|unclear","tags":[{"tag":"...","weight":-5}],"argument":"...","evidence_quote":"кратък откъс","confidence":"low|medium|high"}],"actor_positions":[{"actor":"...","stance":"...","tags":[{"tag":"...","weight":0}],"comment_ids":[]}],"link_map":[{"from":"...","to":"...","relation":"supports|opposes|qualifies|evidence_for|evidence_against","weight":0.0,"evidence":["..."]}],"deformation_analysis":{"method":"...","baseline_frame":"...","observed_frame":"...","dimensions":[{"dimension":"...","proposal_frame":0,"comment_frame":0,"delta":0,"direction":"...","evidence":["comment id/document title"],"confidence":"low|medium|high"}],"overall_shift":0,"interpretation":"...","limitations":[]},"data_gaps":[],"sources_used":[]}. Тегове и тежести са аналитични оценки, не факти. Скала за stance weight: -5 силно против, 0 неутрално/неясно, +5 силно подкрепя. За deformation_analysis сравни рамката на предложението с рамките в коментарите по проблем, цели, засегнати групи, разпределение на разходи/ползи, инструмент/права и доказателства. proposal_frame и comment_frame са интензитет 0..5; delta = comment_frame - proposal_frame; overall_shift е 0..100 и означава само индикатор за промяна на рамката, не измерено обществено въздействие. Прилагай само когато има източникова опора; иначе оставяй dimension празно и посочвай ограничението. actor_positions обобщава авторите в заредените коментари, не представителност на населението. Не представяй промяна във времето без версии/дати като доказана."""
        response = _request(
            f"{base_url}/chat/completions",
            {
                "model": model_id,
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "Направи оценката за следните локални данни.\n" + json.dumps(bundle, ensure_ascii=False)},
                ],
            },
        )
        content = response["choices"][0]["message"]["content"]
        result = _parse_content(content)
        _calculate_frame_shift(result)
        folder = db.CONSULTATION_STORE / consultation_id / "analyses" / str(run_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "analysis.md").write_text(_markdown(result, run_id, model_id), encoding="utf-8")
        db.finish_analysis_run(run_id, status="complete", model_id=model_id, result=result)
    except Exception as error:  # Record local connection/model errors for the focused UI.
        db.finish_analysis_run(run_id, status="failed", error=str(error))
