# Telegram-бот закупки сахара

Закрытый бот для менеджера закупки и приглашённых поставщиков. Утром считает индикатив по базису Москвы с [isco-i.ru](https://isco-i.ru/), затем ведёт торг: запрос, ставки, обезличенное табло и закрытие объёма.

Бот: [@shop_ai_assistant_hh_bot](https://t.me/shop_ai_assistant_hh_bot). Проверяющему `@dmitbor` роль менеджера выдаётся при `/start`.

Разработка велась в Cursor с моделью Grok. Запись встречи расшифрована локально (whisper.cpp). Тексты промтов и разбор таблицы ISCO после этого выверены по коду и тестам.

## Документы

- [Техническое задание](docs/01-tehnicheskoe-zadanie.md)
- [RoadMap](docs/02-roadmap.md)
- [Архитектура](docs/03-arhitektura.md)
- [Инструкция пользователю](docs/04-dlya-polzovatelya.md)
- [Инструкция поддержке](docs/05-dlya-podderzhki.md)
- [Инструкция разработчику](docs/06-dlya-razrabotchika.md)
- [Промты LLM](docs/prompts.pdf)

## Запуск

Нужны PostgreSQL, Redis и токен бота. Секреты кладутся в `.env` по образцу `.env.example`.

```bash
docker compose up -d --build
```

Локально, если база и Redis уже запущены:

```bash
pip install -r requirements.txt
python main.py
```

Проверка разбора цен и ставок без Telegram:

```bash
python -m unittest tests.test_indicative -v
```

Без `ISCO_LOGIN` бот честно показывает демонстрационную страницу ISCO и пишет об этом. Без `OPENAI_API_KEY` принимает ставки, где цена и объём указаны явно.
