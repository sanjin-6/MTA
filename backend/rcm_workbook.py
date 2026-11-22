from __future__ import annotations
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
    review_status_column: int | None = None
    review_issue_column: int | None = None
    review_suggestion_column: int | None = None
    source_quotes_column: int | None = None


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
                elif header == "evidencereviewstatus":
                    output_columns["review_status"] = column_number
                elif header == "evidencereviewissue":
                    output_columns["review_issue"] = column_number
                elif header == "reviewsuggestion":
                    output_columns["review_suggestion"] = column_number
                elif header in {"sourcequotesnippets", "sourcequote", "originalquotes"}:
                    output_columns["source_quotes"] = column_number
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
                    review_status_column=output_columns.get("review_status"),
                    review_issue_column=output_columns.get("review_issue"),
                    review_suggestion_column=output_columns.get("review_suggestion"),
                    source_quotes_column=output_columns.get("source_quotes"),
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
        ("source_quotes_column", "Source Quote Snippets"),
        ("review_status_column", "Evidence Review Status"),
        ("review_issue_column", "Evidence Review Issue"),
        ("review_suggestion_column", "Review Suggestion"),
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
            if (
                "导出校验未通过" in result.validation_warning
                or "控制频率" in result.validation_warning
            ) and not labels:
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
        values = (
            (layout.activity_column, _activity_reference_text(result)),
            (layout.frequency_column, result.control_frequency),
            (layout.gap_column, result.control_gap),
            (layout.deficiency_column, result.deficiency),
            (layout.reference_column, _reference_with_sources(result)),
            (layout.source_quotes_column, _source_quote_snippets(result)),
        )
        for column, value in values:
            assert column is not None
            cell = worksheet.cell(row_number, column)
            cell.value = _append_analysis(
                cell.value, value, batch_number, is_follow_up_export
            )
        deficiency_cell = worksheet.cell(row_number, layout.deficiency_column)

        if result.is_deficiency and deficiency_cell is not None:
            deficiency_cell.fill = PatternFill(fill_type="solid", fgColor="FADBD8")
            font = copy(deficiency_cell.font)
            font.bold = True
            font.color = "9C0006"
            deficiency_cell.font = font

    flagged_issues = {
        objective_no: labels
        for objective_no, labels in flagged.items()
        if labels and objective_no not in {
            result.objective_no
            for result in result_by_identifier.values()
            if result.manual_review_override
        }
    }
    if result_by_identifier:
        for objective_no, result in result_by_identifier.items():
            row_number = row_by_identifier[objective_no]
            if objective_no in flagged_issues:
                review_status = "待人工复核"
                review_issue = "；".join(flagged_issues[objective_no])
                review_suggestion = (
                    "回听录音或核对逐字稿后补全结论，或标记证据充足放行后重新导出。"
                )
                status_fill = "FEF3C7"
            elif result.manual_review_override:
                review_status = "已放行"
                review_issue = ""
                review_suggestion = result.manual_review_note.strip()
                status_fill = "D1FAE5"
            else:
                review_status = ""
                review_issue = ""
                review_suggestion = ""
                status_fill = ""
            for column, value in (
                (layout.review_status_column, review_status),
                (layout.review_issue_column, review_issue),
                (layout.review_suggestion_column, review_suggestion),
            ):
                if column is None:
                    continue
                worksheet.cell(row_number, column).value = value
            if status_fill and layout.review_status_column is not None:
                status_cell = worksheet.cell(row_number, layout.review_status_column)
                status_cell.fill = PatternFill(
                    fill_type="solid", fgColor=status_fill
                )

    # The standalone "待复核清单" sheet is superseded by the inline review columns;
    # clear any sheet left over from a previous export so old rows do not mislead.
    if pending_sheet is not None:
        for row in pending_sheet.iter_rows(min_row=3):
            for cell in row:
                cell.value = None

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


_REFERENCE_INTERVAL_MERGE_GAP_SECONDS = 60.0
# 显示的录音时间段在合并结果前后各扩一点，补偿 ASR 行时间与真实出声位置的几秒误差，
# 让真实语音基本落在展示区间内。
_REFERENCE_DISPLAY_PADDING_SECONDS = 15.0


def _numbered_text(text: str) -> str:
    items: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped and stripped not in items:
            items.append(stripped)
    if not items:
        return ""
    return "\n".join(
        f"{index}. {item}" for index, item in enumerate(items, start=1)
    )


def _snippet_key(text: str) -> str:
    return re.sub(r"[\s。．.；;，,、：:！!？?\"'“”‘’]+", "", text or "")


def _activity_reference_text(result: RCMRowAnalysis) -> str:
    if not result.activity_points:
        return _numbered_text(result.current_control_activities)
    evidence_by_id = {
        evidence.evidence_id: evidence
        for evidence in result.evidence
        if evidence.evidence_id
    }
    rendered: list[str] = []
    for point in result.activity_points:
        evidence = [
            evidence_by_id[evidence_id]
            for evidence_id in point.evidence_ids
            if evidence_id in evidence_by_id
        ]
        references = _reference_with_evidence(evidence)
        rendered.append(f"{point.text.strip()} [{references}]" if references else point.text.strip())
    return "\n".join(rendered) or _numbered_text(result.current_control_activities)


def _source_quote_snippets(result: RCMRowAnalysis) -> str:
    snippets: list[str] = []
    seen: set[str] = set()
    for snippet in result.source_quote_snippets:
        text = snippet.strip()
        key = _snippet_key(text)
        if text and key and key not in seen:
            seen.add(key)
            snippets.append(text)
    if not snippets:
        return ""
    return "\n".join(
        f"{index}. 「{snippet}」" for index, snippet in enumerate(snippets, start=1)
    )


def _format_clock(seconds: float) -> str:
    total = int(round(seconds))
    if total < 0:
        total = 0
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _reference_with_evidence(evidence_items: list[EvidenceReference]) -> str:
    ranges_by_source: dict[str, list[tuple[float, float]]] = {}
    names_by_source: dict[str, str] = {}
    for evidence in evidence_items:
        start, end = evidence.start, evidence.end
        if start > end:
            start, end = end, start
        key = evidence.source_id or evidence.source_name or "录音"
        ranges_by_source.setdefault(key, []).append((start, end))
        if evidence.source_name and key not in names_by_source:
            names_by_source[key] = evidence.source_name
    evidence_bounds: list[str] = []
    for key, spans in ranges_by_source.items():
        spans.sort()
        merged: list[list[float]] = []
        for start, end in spans:
            if merged and start <= merged[-1][1] + _REFERENCE_INTERVAL_MERGE_GAP_SECONDS:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        name = names_by_source.get(key) or ("录音" if key == "录音" else f"录音[{key}]")
        ranges = "；".join(
            f"{_format_clock(max(0.0, start - _REFERENCE_DISPLAY_PADDING_SECONDS))}"
            f"–{_format_clock(end + _REFERENCE_DISPLAY_PADDING_SECONDS)}"
            for start, end in merged
        )
        evidence_bounds.append(f"{name}：{ranges}")
    return "\n".join(evidence_bounds)


def _reference_with_sources(result: RCMRowAnalysis) -> str:
    return _reference_with_evidence(result.evidence)
