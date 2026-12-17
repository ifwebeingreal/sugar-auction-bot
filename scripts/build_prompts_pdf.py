"""Собирает docs/prompts.pdf из тех же текстов, что использует бот."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fpdf import FPDF

from app.services.prompts import PROMPTS
FONT = ROOT / "app" / "assets" / "DejaVuSans.ttf"
OUT = ROOT / "docs" / "prompts.pdf"


def main() -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_font("DejaVu", "", str(FONT))
    pdf.add_page()
    pdf.set_font("DejaVu", size=16)
    pdf.multi_cell(0, 9, "Промты общения с LLM")
    pdf.ln(2)
    pdf.set_font("DejaVu", size=11)
    pdf.multi_cell(
        0,
        6,
        "Бот закупки сахара. Модель не считает индикатив и не выбирает победителя: "
        "это делает код по таблице ISCO и журналу ставок.\n\n"
        "Как контролируется ответ:\n"
        "1. Разбор ставки. Если цена модели отличается от числа в сообщении больше чем на 2%, "
        "сохраняется число из сообщения.\n"
        "2. Приглашение. Если в тексте нет площадки, даты или объёма, поставщикам уходит шаблон.\n"
        "3. Пояснения менеджеру строятся только по уже посчитанному контексту. "
        "Нет ключа API — эти промты не вызываются, явные ставки всё равно принимаются.\n\n"
        "Ниже каждый промт и зачем он нужен. Идентификатор совпадает с кодом в app/services/prompts.py.",
    )
    for item in PROMPTS:
        pdf.add_page()
        pdf.set_font("DejaVu", size=14)
        pdf.multi_cell(0, 8, item["title"])
        pdf.ln(1)
        pdf.set_font("DejaVu", size=11)
        pdf.multi_cell(0, 6, f"Идентификатор: {item['id']}")
        pdf.ln(1)
        pdf.multi_cell(0, 6, "Назначение. " + item["purpose"])
        pdf.ln(2)
        pdf.multi_cell(0, 6, "Текст промта")
        pdf.ln(1)
        pdf.set_font("DejaVu", size=10)
        pdf.multi_cell(0, 5, item["text"].strip())
    pdf.output(str(OUT))
    print(OUT)


if __name__ == "__main__":
    main()
