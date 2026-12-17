"""Запасной разбор ставки, если LLM недоступна или разошлась с текстом."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta


def _to_float(token: str) -> float:
    return float(token.replace(" ", "").replace(",", "."))


def parse_bid_regex(text: str) -> dict:
    cleaned = text.replace("\xa0", " ").strip()
    lowered = cleaned.lower()
    volume = None
    volume_match = re.search(
        r"(\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d+)?)\s*(?:тонн\w*|тн\b|т\b)",
        lowered,
        re.I,
    )
    if volume_match:
        volume = _to_float(volume_match.group(1))

    price_kg = None
    price_ton = None
    kg_match = re.search(
        r"(\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d+)?)\s*(?:руб(?:лей|ля|ль)?\.?|₽|р\.?)\s*/?\s*кг",
        lowered,
        re.I,
    )
    ton_match = re.search(
        r"(\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d+)?)\s*(?:руб(?:лей|ля|ль)?\.?|₽|р\.?)\s*/?\s*т(?:онн\w*)?\b",
        lowered,
        re.I,
    )
    if kg_match:
        price_kg = _to_float(kg_match.group(1))
    if ton_match:
        price_ton = _to_float(ton_match.group(1))

    if price_kg is None and price_ton is None:
        bare = re.findall(r"\d+(?:[\s\u00a0]\d{3})*(?:[.,]\d+)?", cleaned)
        leftovers = []
        for token in bare:
            value = _to_float(token)
            if volume is not None and abs(value - volume) < 1e-6:
                continue
            leftovers.append(value)
        if leftovers:
            candidate = leftovers[0]
            if candidate >= 500:
                price_ton = candidate
            elif candidate > 0:
                price_kg = candidate

    refuses = bool(re.search(r"\b(не\s+буд|отказ|не\s+участв|пас)\w*", lowered))
    is_fix = "фикс" in lowered or "прежн" in lowered
    is_bid = bool(price_kg or price_ton or volume or is_fix) and not refuses
    note_parts = []
    if re.search(r"недел", lowered):
        note_parts.append(cleaned)
    return {
        "is_bid": is_bid,
        "price_rub_per_ton": price_ton,
        "price_rub_per_kg": price_kg,
        "volume_tons": volume,
        "delivery_note": " ".join(note_parts)[:300],
        "comment": cleaned[:500],
        "refuses": refuses,
    }


def normalize_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    return digits


def parse_ru_date(value: str, today: date | None = None) -> date | None:
    text = (value or "").strip().lower()
    if text in {"авто", "автоматом", "+5", "через 5", "через 5 дней"}:
        base = today or date.today()
        return base + timedelta(days=5)
    match = re.search(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?", text)
    if not match:
        return None
    day = int(match.group(1))
    month = int(match.group(2))
    year_raw = match.group(3)
    if year_raw is None:
        year = (today or date.today()).year
    else:
        year = int(year_raw)
        if year < 100:
            year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_positive(value: str) -> float | None:
    match = re.search(r"\d+(?:[.,]\d+)?", (value or "").replace(" ", ""))
    if not match:
        return None
    number = float(match.group(0).replace(",", "."))
    if number < 0:
        return None
    return number


def as_date(value: datetime | date) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value
