"""Transparent, reviewable civic index calculations, version 1."""

from __future__ import annotations

from typing import Any

VERSION = "1.0"
PILLARS = {
    "quality": {
        "label": "Качество на предложението",
        "criteria": {
            "problem": "Проблем и базова ситуация",
            "objectives": "Цели и измеримост",
            "alternatives": "Алтернативи и сравнение",
            "impacts": "Ползи, разходи и разпределение",
            "implementation": "Изпълнение, мониторинг и съгласуваност",
        },
    },
    "participation": {
        "label": "Гражданско участие",
        "criteria": {
            "access": "Достъп, информация и срок",
            "inclusion": "Обхват на засегнатите групи",
            "contributions": "Конкретност и аргументи на становищата",
            "feedback": "Отговор и проследимост на предложенията",
        },
    },
}
RISK_TYPES = {
    "legal": "Правен риск",
    "implementation": "Изпълнение и капацитет",
    "financial": "Финансово въздействие",
    "rights": "Права и неравенства",
    "transparency": "Прозрачност и участие",
}


def calculate(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Оценката трябва да е обект.")
    assessments = payload.get("assessments", {})
    risks = payload.get("risks", {})
    if not isinstance(assessments, dict) or not isinstance(risks, dict):
        raise ValueError("Невалидни показатели или рискове.")
    normalized: dict[str, Any] = {}
    results: dict[str, Any] = {}
    for pillar, definition in PILLARS.items():
        items = assessments.get(pillar, {})
        if not isinstance(items, dict):
            raise ValueError("Невалидни показатели.")
        normalized[pillar] = {}
        scored = []
        for key in definition["criteria"]:
            item = items.get(key, {})
            if not isinstance(item, dict):
                raise ValueError("Невалиден показател.")
            value = item.get("score")
            evidence = str(item.get("evidence") or "").strip()[:3000]
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value not in range(5)):
                raise ValueError("Всеки показател е цяло число от 0 до 4 или неизвестен.")
            if value is not None and not evidence:
                raise ValueError("Всеки оценен показател изисква източник и кратка обосновка.")
            normalized[pillar][key] = {"score": value, "evidence": evidence}
            if value is not None:
                scored.append(value)
        total = len(definition["criteria"])
        results[pillar] = {"score": round(sum(scored) / total * 25, 1) if len(scored) == total else None,
                           "scored": len(scored), "total": total}
    normalized_risks: dict[str, Any] = {}
    risk_results: dict[str, Any] = {}
    for key in RISK_TYPES:
        item = risks.get(key, {})
        if not isinstance(item, dict):
            raise ValueError("Невалиден риск.")
        likelihood, impact = item.get("likelihood"), item.get("impact")
        evidence = str(item.get("evidence") or "").strip()[:3000]
        for value in (likelihood, impact):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value not in range(1, 6)):
                raise ValueError("Вероятност и последица се оценяват от 1 до 5 или остават неизвестни.")
        if (likelihood is None) != (impact is None):
            raise ValueError("За риск са необходими и вероятност, и последица.")
        if likelihood is not None and not evidence:
            raise ValueError("Всеки оценен риск изисква източник и кратка обосновка.")
        normalized_risks[key] = {"likelihood": likelihood, "impact": impact, "evidence": evidence}
        risk_results[key] = round((likelihood * impact - 1) / 24 * 100, 1) if likelihood is not None and impact is not None else None
    quality, participation = results["quality"]["score"], results["participation"]["score"]
    overall = round((quality + participation) / 2, 1) if quality is not None and participation is not None else None
    return {"version": VERSION, "assessments": normalized, "risks": normalized_risks,
            "pillars": results, "overall": overall, "risk_scores": risk_results}
