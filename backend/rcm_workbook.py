import re
from copy import copy
from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from openpyxl.workbook.workbook import Workbook

from backend.schemas import RCMObjective, RCMRootAnalysis, RCMRowAnalysis

_EXPORT_HISTORY_SHEET = "__MTA_EXPORT_HISTORY__"
_EXPORT_HISTORY_HEADER = "MTA workpaper export history"


@dataclass(frozen=True)
class _RCMLayout:
    sheet_name: str
    header_row: int
    objective_column: int
    identifier_column: int | None
    procedure_column: int | None
    activity_column: int | None
    frequency_column: int | None
    walkthrough_column: int | None
    gap_column: int | None
    deficiency_column: int | None
    reference_column: int | None


def _normalize_header(value: object) -> str:
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


_IDENTIFIER_PATTERN = re.compile(
    r"^\s*(?P<identifier>"
    r"(?:[A-Za-z]{1,6}[._\-])?"
    r"\d{1,4}(?:[._\-]\d{1,4})*"
    r"(?:[._\-][A-Za-z])?"
    r")(?=[\s)\]）。、,，:：;\-—.．]|$)"
)
_CHINESE_NUMERAL_IDENTIFIER_PATTERN = re.compile(
    r"^\s*(?P<identifier>"
    r"[一二三四五六七八九十百零〇壹貳參肆伍陸柒捌玖拾]{1,8}"
    r")(?=[\s、。．)\]）:：\-—]|$)"
)


def _objective_identifier(value: object) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))

    text = str(value).strip()
    if not text:
        return ""
    for pattern in (_IDENTIFIER_PATTERN, _CHINESE_NUMERAL_IDENTIFIER_PATTERN):
        match = pattern.match(text)
        if match:
            return match.group("identifier")
    return text


def _find_layout(workbook: Workbook) -> _RCMLayout:
    for worksheet in workbook.worksheets:
        for row_number in range(1, min(worksheet.max_row, 50) + 1):
            objective_column = None
            identifier_column = None
            procedure_column = None
            output_columns: dict[str, int] = {}
            for column_number in range(1, worksheet.max_column + 1):
                header = _normalize_header(worksheet.cell(row_number, column_number).value)
                if header in {"controlobjectiveno", "objectiveno"}:
                    identifier_column = column_number
                elif header in {"controlobjective", "controlobjectives"}:
                    objective_column = column_number
                elif header == "keyprocedure":
                    procedure_column = column_number
                elif header == "currentcontrolactivities":
                    output_columns["activity"] = column_number
                elif header == "frequencyofcontrolactivities":
                    output_columns["frequency"] = column_number
                elif header == "walkthroughdocument":
                    output_columns["walkthrough"] = column_number
                elif header.startswith("controlgapnoted"):
                    output_columns["gap"] = column_number
                elif header == "deficiency":
                    output_columns["deficiency"] = column_number
                elif header.startswith("reference"):
                    output_columns["reference"] = column_number
            if objective_column is not None:
                if procedure_column is None:
                    raise ValueError(
                        "Could not find a 'Key Procedure' column in the RCM header."
                    )
                return _RCMLayout(
                    sheet_name=worksheet.title,
                    header_row=row_number,
                    objective_column=objective_column,
                    identifier_column=identifier_column,
                    procedure_column=procedure_column,
                    activity_column=output_columns.get("activity"),
                    frequency_column=output_columns.get("frequency"),
                    walkthrough_column=output_columns.get("walkthrough"),
                    gap_column=output_columns.get("gap"),
                    deficiency_column=output_columns.get("deficiency"),
                    reference_column=output_columns.get("reference"),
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
    identifier_rows: dict[str, list[int]] = {}

    for row_number in range(layout.header_row + 1, worksheet.max_row + 1):
        raw_objective = worksheet.cell(row_number, layout.objective_column).value
        raw_identifier = (
            worksheet.cell(row_number, layout.identifier_column).value
            if layout.identifier_column is not None
            else None
        )
        objective_no = _objective_identifier(raw_identifier) or _objective_identifier(
            raw_objective
        )
        if not objective_no:
            continue
        identifier_rows.setdefault(objective_no, []).append(row_number)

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
    duplicates = {
        identifier: rows
        for identifier, rows in identifier_rows.items()
        if len(rows) > 1
    }
    if duplicates:
        duplicate_details = "; ".join(
            f"{identifier}（第 {', '.join(map(str, rows))} 行）"
            for identifier, rows in sorted(duplicates.items())
        )
        raise ValueError(
            f"RCM 工作表“{worksheet.title}”存在重复控制目标编号：{duplicate_details}。"
            "请在工作簿中为每个控制目标设置唯一编号后重新上传；系统不会自动合并或跳过重复项。"
        )
    return objectives


def export_workpaper(source: bytes, analysis: RCMRootAnalysis) -> bytes:
    workbook = _open_workbook(source)
    history = workbook[_EXPORT_HISTORY_SHEET] if _EXPORT_HISTORY_SHEET in workbook.sheetnames else None
    if history is not None and (
        history.sheet_state != "hidden"
        or history["A1"].value != _EXPORT_HISTORY_HEADER
    ):
        raise ValueError(
            f"The workbook uses the reserved worksheet name {_EXPORT_HISTORY_SHEET}."
        )
    is_follow_up_export = bool(
        history is not None
        and history.sheet_state == "hidden"
        and history["A1"].value == _EXPORT_HISTORY_HEADER
        and history.max_row > 1
    )
    batch_number = history.max_row if is_follow_up_export and history is not None else 1
    layout = _find_layout(workbook)
    worksheet = workbook[layout.sheet_name]
    objectives = read_rcm_objectives(source)
    row_by_identifier = {objective.objective_no: objective.worksheet_row for objective in objectives}
    if len(analysis.results) != len({result.objective_no for result in analysis.results}):
        raise ValueError("Analysis contains duplicate control objective identifiers.")
    for result in analysis.results:
        classified = bool(
            result.current_control_activities
            or result.control_frequency
            or result.walkthrough_document
            or result.control_gap
            or result.deficiency
            or result.reference
            or result.updated_status
            or result.change_type
            or result.is_deficiency
        )
        if result.validation_warning and classified:
            raise ValueError(
                f"Control objective {result.objective_no} has a validation warning "
                "and cannot be exported as a finding."
            )
        if classified and (
            not result.evidence
            or any(not evidence.quote.strip() for evidence in result.evidence)
        ):
            raise ValueError(
                f"Control objective {result.objective_no} has no quoted recording "
                "evidence and cannot be exported as a finding."
            )
    result_by_identifier = {result.objective_no: result for result in analysis.results}

    unknown_identifiers = set(result_by_identifier) - set(row_by_identifier)
    if unknown_identifiers:
        raise ValueError(
            "Analysis contains unknown control objective identifiers: "
            + ", ".join(sorted(unknown_identifiers))
        )
    has_dedicated_output_columns = any(
        column is not None
        for column in (
            layout.activity_column,
            layout.frequency_column,
            layout.walkthrough_column,
            layout.gap_column,
            layout.deficiency_column,
            layout.reference_column,
        )
    )

    for objective_no, result in result_by_identifier.items():
        row_number = row_by_identifier[objective_no]
        if has_dedicated_output_columns:
            values = (
                (layout.activity_column, result.current_control_activities),
                (layout.frequency_column, result.control_frequency),
                (layout.walkthrough_column, result.walkthrough_document),
                (layout.gap_column, result.control_gap),
                (layout.deficiency_column, result.deficiency),
                (layout.reference_column, _reference_with_sources(result)),
            )
            for column, value in values:
                if column is not None:
                    cell = worksheet.cell(row_number, column)
                    cell.value = _append_analysis(
                        cell.value, value, batch_number, is_follow_up_export
                    )
            deficiency_cell = (
                worksheet.cell(row_number, layout.deficiency_column)
                if layout.deficiency_column is not None
                else None
            )
        else:
            activity_cell = worksheet.cell(row_number, 8)
            activity_cell.value = _append_analysis(
                activity_cell.value,
                (
                    f"当前控制活动：{result.current_control_activities}\n"
                    f"控制频率：{result.control_frequency}\n"
                    f"走访记录：{result.walkthrough_document}"
                ),
                batch_number,
                is_follow_up_export,
            )
            gap_cell = worksheet.cell(row_number, 9)
            gap_cell.value = _append_analysis(
                gap_cell.value, result.control_gap, batch_number, is_follow_up_export
            )
            deficiency_value = worksheet.cell(row_number, 10)
            deficiency_value.value = _append_analysis(
                deficiency_value.value,
                result.deficiency,
                batch_number,
                is_follow_up_export,
            )
            reference_cell = worksheet.cell(row_number, 11)
            reference_cell.value = _append_analysis(
                reference_cell.value,
                _reference_with_sources(result),
                batch_number,
                is_follow_up_export,
            )
            deficiency_cell = worksheet.cell(row_number, 10)

        if result.is_deficiency and deficiency_cell is not None:
            deficiency_cell.fill = PatternFill(fill_type="solid", fgColor="FADBD8")
            font = copy(deficiency_cell.font)
            font.bold = True
            font.color = "9C0006"
            deficiency_cell.font = font

    if history is None:
        history = workbook.create_sheet(_EXPORT_HISTORY_SHEET)
        history.sheet_state = "hidden"
        history["A1"] = _EXPORT_HISTORY_HEADER
    history.append([f"访谈批次 {batch_number}"])

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _append_analysis(
    existing: object,
    new_value: str,
    batch_number: int,
    is_follow_up_export: bool,
) -> str:
    previous = str(existing).strip() if existing is not None else ""
    current = new_value.strip()
    if not is_follow_up_export or not previous or not current:
        return current or previous
    return f"{previous}\n\n【访谈批次 {batch_number}】\n{current}"


def _reference_with_sources(result: RCMRowAnalysis) -> str:
    references = [result.reference.strip()] if result.reference.strip() else []
    references.extend(
        f"{evidence.source_name or '录音'} [{evidence.source_id}] "
        f"{evidence.start:g}s–{evidence.end:g}s"
        for evidence in result.evidence
    )
    return "\n".join(references)
