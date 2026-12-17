"""Вызовы OpenAI-совместимого API. Расчёт индикатора здесь не делается."""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

from app.services.prompts import BID_PARSE, CONSTRAINTS, EXPLAIN, INVITE, MANAGER_QA
from config import config

logger = logging.getLogger(__name__)


class LlmError(Exception):
    pass


def llm_configured() -> bool:
    return bool((config.llm.openai_api_key or "").strip())


async def _chat(system: str, user: str, *, json_mode: bool) -> str:
    if not llm_configured():
        raise LlmError("Ключ LLM не задан.")
    url = config.llm.openai_base_url.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": config.llm.openai_model,
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {config.llm.openai_api_key}",
        "Content-Type": "application/json",
    }
    timeout = aiohttp.ClientTimeout(total=40)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, headers=headers, json=payload) as response:
                body = await response.text()
                if response.status >= 400 and json_mode:
                    payload.pop("response_format", None)
                    async with session.post(url, headers=headers, json=payload) as retry:
                        body = await retry.text()
                        if retry.status >= 400:
                            raise LlmError(f"LLM ответила статусом {retry.status}.")
                elif response.status >= 400:
                    raise LlmError(f"LLM ответила статусом {response.status}.")
    except aiohttp.ClientError as exc:
        raise LlmError("Сервис LLM сейчас недоступен.") from exc

    try:
        data = json.loads(body)
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise LlmError("LLM вернула ответ без текста.") from exc


def _load_json(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[-1]
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("json is not an object")
    return data


async def parse_bid_llm(text: str) -> dict | None:
    if not llm_configured():
        return None
    try:
        raw = await _chat(BID_PARSE, text, json_mode=True)
        data = _load_json(raw)
    except (LlmError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("bid parse failed: %s", exc)
        return None
    return {
        "is_bid": bool(data.get("is_bid")),
        "price_rub_per_ton": _num(data.get("price_rub_per_ton")),
        "price_rub_per_kg": _num(data.get("price_rub_per_kg")),
        "volume_tons": _num(data.get("volume_tons")),
        "delivery_note": str(data.get("delivery_note") or "")[:300],
        "comment": str(data.get("comment") or "")[:500],
    }


async def constraint_summary(text: str) -> str:
    if not llm_configured():
        return ""
    try:
        raw = await _chat(CONSTRAINTS, text, json_mode=True)
        data = _load_json(raw)
    except (LlmError, ValueError, json.JSONDecodeError) as exc:
        logger.warning("constraints failed: %s", exc)
        return ""
    summary = str(data.get("summary") or "").strip()
    flags = []
    if data.get("limits_volume"):
        flags.append("объём ограничен")
    if data.get("shifts_dates"):
        flags.append("другая дата поставки")
    if data.get("refuses"):
        flags.append("отказ от участия")
    if flags and summary:
        return ", ".join(flags) + ". " + summary
    return summary or ", ".join(flags)


async def draft_invite(facts: str, fallback: str) -> str:
    if not llm_configured():
        return fallback
    try:
        text = (await _chat(INVITE, facts, json_mode=False)).strip()
    except LlmError as exc:
        logger.warning("invite draft failed: %s", exc)
        return fallback
    required = [line.split(":", 1)[1].strip() for line in facts.splitlines() if ":" in line]
    if any(part and part not in text for part in required):
        logger.info("invite draft dropped a required field, using template")
        return fallback
    return text


async def explain_for_manager(context: str) -> str | None:
    if not llm_configured():
        return None
    try:
        return (await _chat(EXPLAIN, context, json_mode=False)).strip()
    except LlmError as exc:
        logger.warning("explain failed: %s", exc)
        return None


async def answer_manager(context: str, question: str) -> str | None:
    if not llm_configured():
        return None
    try:
        return (
            await _chat(MANAGER_QA, f"Контекст:\n{context}\n\nВопрос:\n{question}", json_mode=False)
        ).strip()
    except LlmError as exc:
        logger.warning("manager qa failed: %s", exc)
        return None


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return number
