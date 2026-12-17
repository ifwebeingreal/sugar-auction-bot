import unittest
from datetime import date
from types import SimpleNamespace

from app.services.isco import parse_isco_html
from app.services.text_parse import parse_bid_regex, parse_ru_date
from app.services.trading import allocate, merge_bid_parse

SAMPLE = """
<tr bgcolor="#CCCCFF">
<td>21/01/16</td><td>22/01/16</td><td>28/01/16</td><td>+/-</td>
</tr>
<tr><td><a href="c45.htm">Москва</a></td>
<td>40-60 mt</td>
<td>47,80</td><td>48,70</td><td>48,40</td><td>-0,10</td>
</tr>
<tr><td>1-20 mt min</td><td>48,00</td></tr>
"""


class IscoParserTest(unittest.TestCase):
    def test_moscow_wagon_price_drops_delta(self):
        quote = parse_isco_html(SAMPLE, "isco_public_demo")
        self.assertEqual(
            quote.dates,
            [date(2016, 1, 21), date(2016, 1, 22), date(2016, 1, 28)],
        )
        self.assertEqual(quote.prices_rub_kg, [47.80, 48.70, 48.40])

    def test_picks_exact_date_or_previous(self):
        quote = parse_isco_html(SAMPLE, "isco_public_demo")
        found, price, _ = quote.price_for(date(2016, 1, 22))
        self.assertEqual(found, date(2016, 1, 22))
        self.assertEqual(price, 48.70)
        found, price, note = quote.price_for(date(2016, 1, 27))
        self.assertEqual(found, date(2016, 1, 22))
        self.assertIn("предыдущ", note)


class BidParseTest(unittest.TestCase):
    def test_ton_and_volume(self):
        parsed = parse_bid_regex("54500 руб/т на 80 тонн, только ближайшая неделя")
        self.assertEqual(parsed["price_rub_per_ton"], 54500)
        self.assertEqual(parsed["volume_tons"], 80)
        self.assertTrue(parsed["is_bid"])

    def test_kg_price(self):
        parsed = parse_bid_regex("56,5 руб/кг на 40 т")
        self.assertEqual(parsed["price_rub_per_kg"], 56.5)
        self.assertEqual(parsed["volume_tons"], 40)

    def test_llm_disagreement_keeps_explicit_number(self):
        regex_text = "54000 руб/т"
        merged = merge_bid_parse(
            regex_text,
            {"is_bid": True, "price_rub_per_ton": 99999, "price_rub_per_kg": None, "volume_tons": None},
        )
        self.assertEqual(merged["price_rub_ton"], 54000)

    def test_kg_is_converted_when_ton_missing(self):
        merged = merge_bid_parse(
            "50 руб/кг",
            None,
        )
        self.assertEqual(merged["price_rub_ton"], 50000)

    def test_delivery_plus_five_days(self):
        self.assertEqual(parse_ru_date("авто", date(2026, 12, 17)), date(2026, 12, 22))


class AllocateTest(unittest.TestCase):
    def test_splits_volume_and_skips_shadow(self):
        auction = SimpleNamespace(volume_tons=200)
        bids = [
            SimpleNamespace(is_shadow=True, withdrawn=False, price_rub_ton=50000, volume_tons=200, created_at=1),
            SimpleNamespace(is_shadow=False, withdrawn=False, price_rub_ton=54000, volume_tons=60, created_at=2, company="А"),
            SimpleNamespace(is_shadow=False, withdrawn=False, price_rub_ton=55000, volume_tons=200, created_at=3, company="Б"),
        ]
        taken, left = allocate(auction, bids)
        self.assertEqual(left, 0)
        self.assertEqual(taken[0][0].company, "А")
        self.assertEqual(taken[0][1], 60)
        self.assertEqual(taken[1][0].company, "Б")
        self.assertEqual(taken[1][1], 140)


if __name__ == "__main__":
    unittest.main()
