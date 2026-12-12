import json
import re
import tempfile
import unittest
from pathlib import Path

from build import build, parse_sheet


def example_rows():
    return [
        [None, "Служебная строка"],
        [],
        [],
        ["№", "Вид работы", 2, "11", "Итого"],
        [None, "#00_Первичная фиксация", "Фото ", "Нет"],
        [None, "#08_пол — Подготовка"],
        [None, "Укладка покрытия", "СК", None, "сводная формула"],
        [None, "Установка плинтуса", "Н/П", "В работе"],
    ]


class BuildTests(unittest.TestCase):
    def test_numeric_columns_inspection_and_trailing_empty_marks(self):
        site = parse_sheet("Объект_1", example_rows())
        self.assertEqual(site["apartments"], ["2", "11"])
        self.assertEqual(site["inspection"], ["Фото", "Нет"])
        self.assertEqual(site["groups"][0]["id"], 8)
        self.assertEqual(site["groups"][0]["tasks"][0]["marks"], ["СК", ""])
        self.assertEqual(len(site["groups"][0]["tasks"]), 2)

    def test_duplicate_apartment_is_an_error(self):
        rows = example_rows()
        rows[3][3] = "02"
        with self.assertRaisesRegex(ValueError, "дубликаты"):
            parse_sheet("Объект_1", rows)

    def test_bad_status_does_not_replace_the_last_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "index.html"
            rows = example_rows()
            build([("Объект_1", rows)], output)
            previous = output.read_bytes()
            rows[6][3] = "Новый статус"
            with self.assertRaisesRegex(ValueError, "строка 7, кв. 11"):
                build([("Объект_1", rows)], output)
            self.assertEqual(output.read_bytes(), previous)

    def test_markup_in_data_stays_inside_json(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "index.html"
            rows = example_rows()
            rows[6][1] = "</script><b>Работа</b>"
            build([("Объект_1", rows)], output)
            html = output.read_text(encoding="utf-8")
            payload = re.search(r'id="data">(.*?)</script>', html).group(1)
            self.assertNotIn("<", payload)
            tasks = json.loads(payload)["sites"][0]["groups"][0]["tasks"]
            self.assertEqual(tasks[0]["name"], rows[6][1])
            self.assertNotIn("Служебная строка", html)


if __name__ == "__main__":
    unittest.main()
