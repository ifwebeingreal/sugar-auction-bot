"""Цены ISCO: публичная страница и закрытый мониторинг по Basic Auth."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

import aiohttp

from config import config

PUBLIC_URL = "https://isco-i.ru/free/prices/citypr_1.htm"
PRIVATE_URL = "https://www.isco-i.ru/Data/Prices/citypr_1.htm"
USER_AGENT = "Mozilla/5.0 (compatible; SugarIndicativeBot/1.0)"


class IscoError(Exception):
    pass


@dataclass
class MoscowQuote:
    dates: list[date]
    prices_rub_kg: list[float]
    source: str
    warning: str = ""
    fetched_at: datetime = field(default_factory=datetime.now)

    def price_for(self, target: date | None) -> tuple[date, float, str]:
        if not self.dates or not self.prices_rub_kg:
            raise IscoError("В таблице ISCO нет цены Москвы по партии 40–60 т.")
        pairs = list(zip(self.dates, self.prices_rub_kg))
        if target is None:
            quote_date, price = pairs[-1]
            return quote_date, price, "взята последняя опубликованная дата"
        exact = [item for item in pairs if item[0] == target]
        if exact:
            return exact[-1][0], exact[-1][1], "есть колонка на дату торгов"
        earlier = [item for item in pairs if item[0] <= target]
        if earlier:
            quote_date, price = earlier[-1]
            return quote_date, price, "на дату торгов колонки нет, взята ближайшая предыдущая"
        quote_date, price = pairs[0]
        return quote_date, price, "на дату торгов колонки нет, взята самая ранняя в таблице"


def decode_html(raw: bytes) -> str:
    for encoding in ("cp1251", "utf-8"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "Москва" in text:
            return text
    return raw.decode("cp1251", errors="replace")


def _parse_number(token: str) -> float:
    return float(token.replace(" ", "").replace(",", "."))


def parse_isco_html(html: str, source: str) -> MoscowQuote:
    raw_dates = []
    for header in re.finditer(r'bgcolor="#CCCCFF"(.*?)</tr>', html, re.S | re.I):
        found = re.findall(r"(\d{2})/(\d{2})/(\d{2})", header.group(1))
        if found:
            raw_dates = found
            break
    if not raw_dates:
        raise IscoError("В шапке ISCO нет дат.")
    dates = [date(2000 + int(year), int(month), int(day)) for day, month, year in raw_dates]

    moscow = re.search(
        r">\s*Москва\s*</a>.*?40-60 mt(.*?)1-20 mt",
        html,
        re.S | re.I,
    )
    if not moscow:
        raise IscoError("Не нашёл строку «Москва / 40-60 mt» в таблице ISCO.")
    numbers = [_parse_number(item) for item in re.findall(r"-?\d+,\d+", moscow.group(1))]
    # Последнее число в строке — изменение к предыдущему дню, не цена.
    if len(numbers) == len(dates) + 1:
        numbers = numbers[:-1]
    if len(numbers) < len(dates):
        raise IscoError("В строке Москвы меньше цен, чем дат.")
    prices = numbers[: len(dates)]
    if any(price <= 0 for price in prices):
        raise IscoError("В строке Москвы встретилась неположительная цена.")
    warning = ""
    if source == "isco_public_demo":
        warning = (
            "Открыта демонстрационная страница ISCO: она обновляется редко. "
            "Для цены на сегодня укажите ISCO_LOGIN и ISCO_PASSWORD."
        )
    return MoscowQuote(dates=dates, prices_rub_kg=prices, source=source, warning=warning)


async def fetch_moscow_quote() -> MoscowQuote:
    timeout = aiohttp.ClientTimeout(total=25)
    headers = {"User-Agent": USER_AGENT}
    login = (config.isco.isco_login or "").strip()
    password = (config.isco.isco_password or "").strip()
    private_warning = ""

    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        if login and password:
            try:
                async with session.get(
                    config.isco.isco_private_url or PRIVATE_URL,
                    auth=aiohttp.BasicAuth(login, password),
                ) as response:
                    if response.status == 200:
                        return parse_isco_html(decode_html(await response.read()), "isco_private")
                    private_warning = (
                        f"Закрытый мониторинг ISCO ответил {response.status}. "
                        "Проверьте логин и пароль. Показана открытая страница."
                    )
            except aiohttp.ClientError as exc:
                private_warning = (
                    f"Закрытый мониторинг ISCO недоступен ({exc.__class__.__name__}). "
                    "Показана открытая страница."
                )

        try:
            async with session.get(config.isco.isco_public_url or PUBLIC_URL) as response:
                if response.status != 200:
                    raise IscoError(f"Сайт ISCO ответил статусом {response.status}.")
                quote = parse_isco_html(decode_html(await response.read()), "isco_public_demo")
        except aiohttp.ClientError as exc:
            raise IscoError("Не удалось открыть isco-i.ru. Повторите расчёт чуть позже.") from exc

    if private_warning:
        quote.warning = private_warning + " " + quote.warning
    elif not login:
        quote.warning = quote.warning or (
            "Логин ISCO не задан, поэтому взята открытая страница."
        )
    return quote
