"""Build the ANVASKA dashboard from a Sheets workbook or a local JSON export."""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

PROJECT_DIR = Path(__file__).resolve().parent
STATUSES = ("", "В работе", "Замер", "ПТО", "АОСР", "СК", "Н/П")
INSPECTION_STATUSES = ("", "Да", "Нет", "Фото")
MOSCOW = timezone(timedelta(hours=3))


def cell_text(row, column):
    value = row[column] if column < len(row) else None
    return "" if value is None else str(value).strip()


def parse_sheet(title, rows):
    if len(rows) < 6 or cell_text(rows[3], 1).casefold() != "вид работы":
        raise ValueError(f"{title} — ожидается заголовок «Вид работы» в ячейке B4")
    if not cell_text(rows[4], 1).startswith("#00_"):
        raise ValueError(f"{title} — ожидается строка первичной фиксации в B5")

    columns = [
        (column, cell_text(rows[3], column))
        for column in range(2, len(rows[3]))
        if re.fullmatch(r"[0-9]+", cell_text(rows[3], column))
    ]
    apartments = [number for _, number in columns]
    if not apartments or len(set(map(int, apartments))) != len(apartments):
        raise ValueError(f"{title} — в строке 4 нет номеров квартир или есть дубликаты")

    def read_marks(row, row_number, allowed_statuses):
        marks = [cell_text(row, column) for column, _ in columns]
        for (_, apartment), mark in zip(columns, marks):
            if mark not in allowed_statuses:
                raise ValueError(
                    f"{title}, строка {row_number}, кв. {apartment} — "
                    f"неизвестная отметка {mark!r}"
                )
        return marks

    inspection = read_marks(rows[4], 5, INSPECTION_STATUSES)
    groups = []
    group_ids = set()
    for row_number, row in enumerate(rows[5:], start=6):
        label = cell_text(row, 1)
        if not label:
            if any(cell_text(row, column) for column, _ in columns):
                raise ValueError(f"{title}, строка {row_number} — отметки без названия работы")
            continue
        if label.startswith("#"):
            match = re.match(r"^#(\d+)_(.+)", label)
            if not match:
                raise ValueError(f"{title}, строка {row_number} — неверный заголовок группы")
            group_id = int(match[1])
            if group_id in group_ids or group_id == 0:
                raise ValueError(f"{title}, строка {row_number} — повтор группы {group_id}")
            group_ids.add(group_id)
            display_name = match[2].split("—", 1)[0].replace("_", " ").strip().capitalize()
            groups.append({"id": group_id, "name": display_name, "tasks": []})
            continue
        if not groups:
            raise ValueError(f"{title}, строка {row_number} — работа вне группы")
        groups[-1]["tasks"].append({
            "name": label,
            "marks": read_marks(row, row_number, STATUSES),
        })

    if not any(group["tasks"] for group in groups):
        raise ValueError(f"{title} — список работ пуст")
    return {
        "address": title.replace("_", ", "),
        "apartments": apartments,
        "inspection": inspection,
        "groups": groups,
    }


def read_google_sheets():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    spreadsheet_id = os.environ.get("SHEET_ID", "").strip()
    tab_ids = os.environ.get("SHEET_GIDS", "").strip()
    if not spreadsheet_id or not re.fullmatch(r"\d+(\s*,\s*\d+)*", tab_ids):
        raise ValueError("Укажите SHEET_ID и числовые SHEET_GIDS через запятую")
    allowed_ids = set(map(int, tab_ids.split(",")))
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]
    )
    base_url = "https://sheets.googleapis.com/v4/spreadsheets/" + quote(spreadsheet_id, safe="")
    with AuthorizedSession(credentials) as session:
        response = session.get(base_url, params={"fields": "sheets(properties(title,hidden,sheetId))"}, timeout=30)
        response.raise_for_status()
        tabs = [sheet["properties"] for sheet in response.json()["sheets"]]
        titles = [
            tab["title"] for tab in tabs
            if tab["sheetId"] in allowed_ids and not tab.get("hidden", False)
        ]
        if len(titles) != len(allowed_ids):
            raise ValueError("Одна из вкладок SHEET_GIDS отсутствует или скрыта")

        # Quoted tab names also work for tabs containing spaces or apostrophes.
        ranges = ["'" + title.replace("'", "''") + "'" for title in titles]
        response = session.get(
            base_url + "/values:batchGet",
            params={"ranges": ranges, "valueRenderOption": "UNFORMATTED_VALUE"},
            timeout=30,
        )
        response.raise_for_status()
        return [
            (title, result.get("values", []))
            for title, result in zip(titles, response.json()["valueRanges"], strict=True)
        ]


def build(sheets, output):
    sites = [parse_sheet(title, rows) for title, rows in sheets]
    if not sites:
        raise ValueError("Нет объектов для отчёта")
    payload = {
        "builtAt": datetime.now(MOSCOW).isoformat(timespec="seconds"),
        "statuses": list(STATUSES),
        "inspectionStatuses": list(INSPECTION_STATUSES),
        "sites": sites,
    }
    # The JSON script element must never contain a literal HTML closing tag.
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (PROJECT_DIR / "template.html").read_text(encoding="utf-8").replace("DATA_JSON", data, 1)

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix=".stats-", suffix=".tmp", dir=output.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(html)
        temporary.chmod(0o644)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return sites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path, help="Local JSON export")
    parser.add_argument("--output", type=Path, default=PROJECT_DIR / "index.html")
    args = parser.parse_args()
    try:
        sheets = json.loads(args.input.read_text(encoding="utf-8")) if args.input else read_google_sheets()
        sites = build(sheets, args.output)
    except (ValueError, OSError, ImportError) as error:
        print(f"Сборка не выполнена. {error}", file=sys.stderr)
        return 1
    print(f"Объектов {len(sites)}. Квартир {sum(len(site['apartments']) for site in sites)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
