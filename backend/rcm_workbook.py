import re
from datetime import datetime, timezone
from copy import copy
from dataclasses import dataclass, replace
from io import BytesIO
from typing import BinaryIO
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from openpyxl.workbook.workbook import Workbook

from backend.schemas import RCMObjective, RCMRootAnalysis, RCMRowAnalysis

_EXPORT_HISTORY_SHEET = "__MTA_EXPORT_HISTORY__"
_EXPORT_HISTORY_HEADER = "MTA workpaper export history"
_MANUAL_REVIEW_SHEET = "__MTA_MANUAL_REVIEW__"
_MANUAL_REVIEW_HEADER = "MTA manual evidence review overrides"
_PENDING_REVIEW_SHEET = "待复核清单"
_PENDING_REVIEW_HEADER = "待人工复核的结论（本轮结论字段未写入）"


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
    current_category = ""

    def procedure_value(row_number: int) -> object:
        column = layout.procedure_column
        if column is None:
            return None
        for merged in worksheet.merged_cells.ranges:
            if merged.min_row <= row_number <= merged.max_row and merged.min_col <= column <= merged.max_col:
                return worksheet.cell(merged.min_row, merged.min_col).value
        return worksheet.cell(row_number, column).value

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
            procedure = str(procedure_value(row_number) or "").strip()
            # Merged cells leave the following rows blank; the heading row carries the group name.
            if procedure and not re.fullmatch(r"\d+[.、]?", procedure):
                current_category = procedure
        objectives.append(
            RCMObjective(
                objective_no=objective_no,
                control_objective=str(raw_objective).strip(),
                key_procedure=procedure,
                worksheet_row=row_number,
                category=current_category,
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


def _complete_output_columns(workbook: Workbook, layout: _RCMLayout) -> _RCMLayout:
    worksheet = workbook[layout.sheet_name]
    output_headers = (
        ("activity_column", "Current Control Activities"),
        ("frequency_column", "Frequency of control activities"),
        ("walkthrough_column", "Walkthrough document"),
        ("gap_column", "Control gap noted"),
        ("deficiency_column", "Deficiency"),
        ("reference_column", "Reference"),
    )
    columns = {name: getattr(layout, name) for name, _ in output_headers}
    template_column = next((column for column in columns.values() if column is not None), layout.procedure_column)
    assert template_column is not None
    template_width = worksheet.column_dimensions[worksheet.cell(layout.header_row, template_column).column_letter].width

    for name, header in output_headers:
        if columns[name] is not None:
            continue
        column = worksheet.max_column + 1
        columns[name] = column
        header_cell = worksheet.cell(layout.header_row, column, header)
        source_header = worksheet.cell(layout.header_row, template_column)
        if source_header.has_style:
            header_cell._style = copy(source_header._style)
        if source_header.number_format:
            header_cell.number_format = source_header.number_format
        if source_header.alignment:
            header_cell.alignment = copy(source_header.alignment)
        letter = worksheet.cell(layout.header_row, column).column_letter
        if template_width is not None:
            worksheet.column_dimensions[letter].width = template_width
        for row_number in range(layout.header_row + 1, worksheet.max_row + 1):
            cell = worksheet.cell(row_number, column)
            source_cell = worksheet.cell(row_number, template_column)
            if source_cell.has_style:
                cell._style = copy(source_cell._style)

    return replace(layout, **columns)


def export_workpaper(
    source: bytes,
    analysis: RCMRootAnalysis,
    pending_issues: list[dict[str, object]] | None = None,
) -> bytes:
    workbook = _open_workbook(source)
    history = workbook[_EXPORT_HISTORY_SHEET] if _EXPORT_HISTORY_SHEET in workbook.sheetnames else None
    if history is not None and (
        history.sheet_state != "hidden"
        or history["A1"].value != _EXPORT_HISTORY_HEADER
    ):
        raise ValueError(
            f"The workbook uses the reserved worksheet name {_EXPORT_HISTORY_SHEET}."
        )
    review_log = workbook[_MANUAL_REVIEW_SHEET] if _MANUAL_REVIEW_SHEET in workbook.sheetnames else None
    if review_log is not None and (
        review_log.sheet_state != "hidden"
        or review_log["A1"].value != _MANUAL_REVIEW_HEADER
    ):
        raise ValueError(
            f"The workbook uses the reserved worksheet name {_MANUAL_REVIEW_SHEET}."
        )
    pending_sheet = (
        workbook[_PENDING_REVIEW_SHEET]
        if _PENDING_REVIEW_SHEET in workbook.sheetnames
        else None
    )
    if pending_sheet is not None and pending_sheet["A1"].value != _PENDING_REVIEW_HEADER:
        raise ValueError(
            f"The workbook uses the reserved worksheet name {_PENDING_REVIEW_SHEET}."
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
    pending_issues = list(pending_issues or [])
    flagged: dict[str, list[str]] = {}
    for issue in pending_issues:
        labels = flagged.setdefault(str(issue.get("objective_no", "")), [])
        for problem in issue.get("problems") or []:
            text = str(problem)
            if text and text not in labels:
                labels.append(text)
    for result in analysis.results:
        if result.manual_review_override and not result.manual_review_note.strip():
            raise ValueError(
                f"Control objective {result.objective_no} requires a reviewer note "
                "for manual evidence-warning override."
            )
        if result.manual_review_override:
            continue
        if result.validation_warning:
            labels = flagged.setdefault(result.objective_no, [])
            if "导出校验未通过" in result.validation_warning and not labels:
                labels.append(result.validation_warning)
        if not result.evidence or any(
            not evidence.quote.strip() for evidence in result.evidence
        ):
            labels = flagged.setdefault(result.objective_no, [])
            if "缺少可回听的录音证据" not in labels:
                labels.append("缺少可回听的录音证据")
    result_by_identifier = {result.objective_no: result for result in analysis.results}

    unknown_identifiers = set(result_by_identifier) - set(row_by_identifier)
    if unknown_identifiers:
        raise ValueError(
            "Analysis contains unknown control objective identifiers: "
            + ", ".join(sorted(unknown_identifiers))
        )
    if result_by_identifier:
        layout = _complete_output_columns(workbook, layout)
        worksheet = workbook[layout.sheet_name]
    for objective_no, result in result_by_identifier.items():
        row_number = row_by_identifier[objective_no]
        is_flagged = objective_no in flagged
        values = (
            (layout.activity_column, result.current_control_activities),
            (layout.frequency_column, result.control_frequency),
            (layout.walkthrough_column, result.walkthrough_document),
            (layout.gap_column, "" if is_flagged else result.control_gap),
            (layout.deficiency_column, "" if is_flagged else result.deficiency),
            (layout.reference_column, _reference_with_sources(result)),
        )
        for column, value in values:
            assert column is not None
            cell = worksheet.cell(row_number, column)
            cell.value = _append_analysis(
                cell.value, value, batch_number, is_follow_up_export
            )
        deficiency_cell = worksheet.cell(row_number, layout.deficiency_column)

        if result.is_deficiency and not is_flagged and deficiency_cell is not None:
            deficiency_cell.fill = PatternFill(fill_type="solid", fgColor="FADBD8")
            font = copy(deficiency_cell.font)
            font.bold = True
            font.color = "9C0006"
            deficiency_cell.font = font

    flagged_issues = [
        (objective_no, labels)
        for objective_no, labels in flagged.items()
        if labels and objective_no not in {
            result.objective_no
            for result in result_by_identifier.values()
            if result.manual_review_override
        }
    ]
    if flagged_issues:
        if pending_sheet is None:
            pending_sheet = workbook.create_sheet(_PENDING_REVIEW_SHEET)
            pending_sheet.append([_PENDING_REVIEW_HEADER])
            pending_sheet.append(
                ["控制目标编号", "控制目标", "问题", "访谈批次", "生成时间(UTC)", "处理建议"]
            )
        timestamp = datetime.now(timezone.utc).isoformat()
        for objective_no, labels in sorted(flagged_issues):
            result = result_by_identifier.get(objective_no)
            pending_sheet.append(
                [
                    objective_no,
                    result.control_objective if result else "",
                    "；".join(labels),
                    batch_number,
                    timestamp,
                    "回听录音或核对逐字稿后，在溯源页补全结论，或标记证据充足放行后重新导出。",
                ]
            )

    overrides = [result for result in result_by_identifier.values() if result.manual_review_override]
    if overrides:
        if review_log is None:
            review_log = workbook.create_sheet(_MANUAL_REVIEW_SHEET)
            review_log.sheet_state = "hidden"
            review_log.append([_MANUAL_REVIEW_HEADER])
            review_log.append(["控制目标编号", "放行时间(UTC)", "审核说明", "证据警告"])
        for result in overrides:
            review_log.append([
                result.objective_no,
                datetime.now(timezone.utc).isoformat(),
                result.manual_review_note.strip(),
                result.validation_warning,
            ])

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
