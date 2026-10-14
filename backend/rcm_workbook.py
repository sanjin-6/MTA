import re
from copy import copy
from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from openpyxl.workbook.workbook import Workbook

from backend.schemas import RCMObjective, RCMRootAnalysis


@dataclass(frozen=True)
class _RCMLayout:
    sheet_name: str
    header_row: int
    objective_column: int
    procedure_column: int | None


def _normalize_header(value: object) -> str:
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _objective_identifier(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))

    text = str(value).strip()
    match = re.match(
        r"^\s*((?:[A-Za-z]{1,10}[-_])?\d+(?:\.\d+)*)(?=\s|[).:\-]|$)",
        text,
    )
    return match.group(1) if match else text


def _find_layout(workbook: Workbook) -> _RCMLayout:
    for worksheet in workbook.worksheets:
        for row_number in range(1, min(worksheet.max_row, 50) + 1):
            objective_column = None
            procedure_column = None
            for column_number in range(1, worksheet.max_column + 1):
                header = _normalize_header(worksheet.cell(row_number, column_number).value)
                if "controlobjective" in header:
                    objective_column = column_number
                if "keyprocedure" in header:
                    procedure_column = column_number
            if objective_column is not None:
                if procedure_column is None:
                    raise ValueError(
                        "Could not find a 'Key Procedure' column in the RCM header."
                    )
                return _RCMLayout(
                    sheet_name=worksheet.title,
                    header_row=row_number,
                    objective_column=objective_column,
                    procedure_column=procedure_column,
                )

    raise ValueError(
        "Could not find a 'Control objective' column in the first 50 rows of any worksheet."
    )


def _open_workbook(source: bytes | BinaryIO, *, data_only: bool = False) -> Workbook:
    try:
        return load_workbook(BytesIO(source) if isinstance(source, bytes) else source,
                             data_only=data_only, keep_links=False)
    except (BadZipFile, OSError, ValueError) as exc:
        raise ValueError("The uploaded file is not a readable .xlsx workbook.") from exc


def read_rcm_objectives(source: bytes) -> list[RCMObjective]:
    workbook = _open_workbook(source, data_only=True)
    layout = _find_layout(workbook)
    worksheet = workbook[layout.sheet_name]
    objectives: list[RCMObjective] = []
    seen_identifiers: set[str] = set()

    for row_number in range(layout.header_row + 1, worksheet.max_row + 1):
        raw_objective = worksheet.cell(row_number, layout.objective_column).value
        objective_no = _objective_identifier(raw_objective)
        if not objective_no:
            continue
        if objective_no in seen_identifiers:
            raise ValueError(f"Duplicate control objective identifier: {objective_no}")
        seen_identifiers.add(objective_no)

        procedure = ""
        if layout.procedure_column is not None:
            procedure = str(worksheet.cell(row_number, layout.procedure_column).value or "").strip()
        objectives.append(
            RCMObjective(
                objective_no=objective_no,
                control_objective=str(raw_objective).strip(),
                key_procedure=procedure,
                worksheet_row=row_number,
            )
        )

    if not objectives:
        raise ValueError("No control objectives were found below the column header.")
    return objectives


def export_workpaper(source: bytes, analysis: RCMRootAnalysis) -> bytes:
    workbook = _open_workbook(source)
    layout = _find_layout(workbook)
    worksheet = workbook[layout.sheet_name]
    objectives = read_rcm_objectives(source)
    row_by_identifier = {objective.objective_no: objective.worksheet_row for objective in objectives}
    if len(analysis.results) != len({result.objective_no for result in analysis.results}):
        raise ValueError("Analysis contains duplicate control objective identifiers.")
    result_by_identifier = {result.objective_no: result for result in analysis.results}

    unknown_identifiers = set(result_by_identifier) - set(row_by_identifier)
    if unknown_identifiers:
        raise ValueError(
            "Analysis contains unknown control objective identifiers: "
            + ", ".join(sorted(unknown_identifiers))
        )
    missing_identifiers = set(row_by_identifier) - set(result_by_identifier)
    if missing_identifiers:
        raise ValueError(
            "Analysis is missing control objective identifiers: "
            + ", ".join(sorted(missing_identifiers))
        )

    for objective_no, result in result_by_identifier.items():
        row_number = row_by_identifier[objective_no]
        worksheet.cell(row_number, 8).value = (
            f"当前控制活动：{result.current_control_activities}\n"
            f"控制频率：{result.control_frequency}\n"
            f"走访记录：{result.walkthrough_document}"
        )
        worksheet.cell(row_number, 9).value = result.control_gap
        deficiency_cell = worksheet.cell(row_number, 10)
        deficiency_cell.value = result.deficiency
        worksheet.cell(row_number, 11).value = result.reference

        if result.is_deficiency:
            deficiency_cell.fill = PatternFill(fill_type="solid", fgColor="FADBD8")
            font = copy(deficiency_cell.font)
            font.bold = True
            font.color = "9C0006"
            deficiency_cell.font = font

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
