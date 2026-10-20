"""Parse an uploaded historical RCM workpaper (.xlsx / .csv) into structured JSON.

The historical workpaper is a previously classified RCM table. It is converted
into a JSON document so it can be embedded into the prompt sent to the LLM for
incremental re-classification or historical review. Only the table content is
serialized; no formulas or formatting are preserved.
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any, Iterable

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from backend.schemas import RCMObjective

MAX_HISTORICAL_ROWS = 2000
_HEADER_HINTS = (
    "controlobjective",
    "controlobjectiveno",
    "objectiveno",
    "keyprocedure",
    "currentcontrolactivities",
    "frequencyofcontrolactivities",
    "walkthroughdocument",
    "controlgap",
    "deficiency",
    "reference",
    "risk",
    "entity",
    "控制目标",
    "控制点",
    "关键程序",
    "风险",
    "缺陷",
    "现状",
    "访谈证据",
    "复核",
)


def _normalize(value: object) -> str:
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _column_label(index: int) -> str:
    label = ""
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, 26)
        label = chr(65 + remainder) + label
    return label


def _header_index(rows: list[list[object]]) -> int:
    for index, row in enumerate(rows[:50]):
        if any(any(hint in _normalize(cell) for hint in _HEADER_HINTS) for cell in row):
            return index
    for index, row in enumerate(rows):
        if any(_cell_text(cell) for cell in row):
            return index
    return 0


def _build_header(row: list[object]) -> list[str]:
    header: list[str] = []
    used: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = _cell_text(cell) or f"列{_column_label(index)}"
        used[key] = used.get(key, 0) + 1
        if used[key] > 1:
            key = f"{key}_{used[key]}"
        header.append(key)
    return header


def _rows_to_table(rows: Iterable[Iterable[object] | None]) -> dict[str, object] | None:
    cleaned: list[list[object]] = []
    for row in rows:
        if row is None:
            continue
        values = [cell for cell in row]
        if not any(_cell_text(cell) for cell in values):
            continue
        cleaned.append(values)
    if not cleaned:
        return None

    header_row_index = _header_index(cleaned)
    header = _build_header(cleaned[header_row_index])
    data: list[dict[str, str]] = []
    for values in cleaned[header_row_index + 1 : header_row_index + 1 + MAX_HISTORICAL_ROWS]:
        record: dict[str, str] = {}
        for index, key in enumerate(header):
            record[key] = _cell_text(values[index]) if index < len(values) else ""
        if any(value for value in record.values()):
            data.append(record)
    return {"rows": data}


def _parse_xlsx(content: bytes) -> list[dict[str, object]]:
    try:
        workbook = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except (InvalidFileException, KeyError, ValueError) as exc:
        raise ValueError("无法解析历史 RCM 底稿，文件可能已损坏或格式不受支持。") from exc

    tables: list[dict[str, object]] = []
    for worksheet in workbook.worksheets:
        table = _rows_to_table(worksheet.iter_rows(values_only=True))
        if table is not None:
            tables.append({"sheet": worksheet.title, **table})
    return tables


def _parse_csv(content: bytes) -> list[dict[str, object]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("gb18030", errors="replace")
    reader = csv.reader(io.StringIO(text))
    rows = [row for row in reader]
    table = _rows_to_table(rows)
    if table is None:
        return []
    return [{"sheet": "csv", **table}]


def parse_historical_rcm(content: bytes, filename: str | None = None) -> str:
    """Convert an uploaded historical RCM workpaper into a JSON string."""
    name = (filename or "").lower()
    if name.endswith(".csv"):
        tables = _parse_csv(content)
    elif name.endswith((".xlsx", ".xlsm")):
        tables = _parse_xlsx(content)
    else:
        raise ValueError("历史 RCM 底稿必须是 .xlsx 或 .csv 文件。")

    if not tables:
        raise ValueError("历史 RCM 底稿中没有可读取的数据行。")

    return json.dumps(
        {"filename": filename or "historical_rcm", "tables": tables},
        ensure_ascii=False,
    )


def _objective_identifier_from_text(text: str) -> str:
    match = re.match(
        r"^\s*((?:[A-Za-z]{1,10}[-_])?\d+(?:\.\d+)*)(?=\s|[).:\-]|$)",
        text,
    )
    return match.group(1) if match else text.strip()


def read_rcm_objectives_from_csv(content: bytes) -> list[RCMObjective]:
    """Extract RCM control objectives from a CSV historical workpaper."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("gb18030", errors="replace")
    rows = [list(row) for row in csv.reader(io.StringIO(text))]
    cleaned = [row for row in rows if any(_cell_text(cell) for cell in row)]
    if not cleaned:
        return []

    header_index = _header_index(cleaned)
    header = [_normalize(cell) for cell in cleaned[header_index]]

    objective_column = next(
        (index for index, name in enumerate(header) if name in {"controlobjective", "controlobjectives"}),
        None,
    )
    if objective_column is None:
        raise ValueError("Could not find a 'Control objective' column in the CSV.")
    identifier_column = next(
        (index for index, name in enumerate(header) if name in {"controlobjectiveno", "objectiveno"}),
        None,
    )
    procedure_column = next(
        (index for index, name in enumerate(header) if name == "keyprocedure"),
        None,
    )

    objectives: list[RCMObjective] = []
    for row_number, values in enumerate(cleaned[header_index + 1 :], start=header_index + 2):
        objective_text = _cell_text(values[objective_column]) if objective_column < len(values) else ""
        if not objective_text:
            continue
        identifier = (
            _cell_text(values[identifier_column])
            if identifier_column is not None and identifier_column < len(values)
            else ""
        )
        procedure = (
            _cell_text(values[procedure_column])
            if procedure_column is not None and procedure_column < len(values)
            else ""
        )
        objectives.append(
            RCMObjective(
                objective_no=identifier or _objective_identifier_from_text(objective_text),
                control_objective=objective_text,
                key_procedure=procedure,
                worksheet_row=row_number,
            )
        )
    if not objectives:
        raise ValueError("CSV 中没有读取到任何 RCM 控制目标。")
    return objectives

