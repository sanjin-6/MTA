from copy import copy
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from backend.rcm_workbook import (
    _reference_with_sources,
    export_workpaper,
    read_rcm_objectives,
)
from backend.schemas import ActivityPoint, EvidenceReference, RCMRootAnalysis, RCMRowAnalysis


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RCM"
    worksheet.append(["Entity", "Risk", "Key Procedure", "Control objective", "", "", "", "Walkthrough"])
    worksheet.append(["Treasury", "Cash", "Monthly reconciliation", "1.1 Ensure cash is reconciled"])
    worksheet.append(["Treasury", "Access", "Manager approval", "2. Approvals are authorized"])
    worksheet["J2"] = "Existing template value"
    font = copy(worksheet["J2"].font)
    font.italic = True
    worksheet["J2"].font = font
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _provided_template_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(
        [
            "Procedure",
            "Key Procedure",
            "Control objective No.",
            "Control objective",
            "Current Control Activities",
            "Frequency of control activities",
            "Walkthrough document",
            "Control gap noted in walkthough document screening",
            "Deficiency",
            "Reference with issue log",
        ]
    )
    worksheet.append(
        [
            "B1",
            "Bank reconciliation",
            1,
            "Bank accounts are reconciled and independently reviewed.",
            None,
            None,
            None,
            None,
            None,
            None,
        ]
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _analysis() -> RCMRootAnalysis:
    return RCMRootAnalysis(
        results=[
            RCMRowAnalysis(
                objective_no="1.1",
                current_control_activities="每月编制银行对账。",
                control_frequency="每月",
                walkthrough_document="财务人员每月编制银行对账。",
                control_gap="未提及复核证据。",
                deficiency="复核控制未获访谈证据支持。",
                is_deficiency=True,
                reference="00:01:10-00:01:25",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=70,
                        end=85,
                        quote="每月编制银行对账",
                    )
                ],
            ),
            RCMRowAnalysis(
                objective_no="2",
                current_control_activities="经理审批付款。",
                control_frequency="每笔付款",
                walkthrough_document="经理对付款进行审批。",
                control_gap="无",
                deficiency="无",
                is_deficiency=False,
                reference="00:02:00-00:02:18",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=120,
                        end=138,
                        quote="经理审批付款",
                    )
                ],
            ),
        ]
    )


def test_reads_key_procedure_group_for_each_objective() -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RCM"
    worksheet.append(["Key Procedure", "Control objective No.", "Control objective"])
    worksheet.append(["01 外包商选择及评估", None, None])
    worksheet.merge_cells("A2:A4")
    worksheet.append([None, 1, "外包商需进行准入审查"])
    worksheet.append([None, 2, "外包商选择须经审批"])
    worksheet.append(["02 外包商定期表现评估", 3, "定期复核外包商表现"])
    output = BytesIO()
    workbook.save(output)

    objectives = read_rcm_objectives(output.getvalue())

    assert [objective.category for objective in objectives] == [
        "01 外包商选择及评估",
        "01 外包商选择及评估",
        "02 外包商定期表现评估",
    ]


def test_reads_objectives_from_detected_headers() -> None:
    objectives = read_rcm_objectives(_workbook_bytes())

    assert [(item.objective_no, item.worksheet_row) for item in objectives] == [
        ("1.1", 2),
        ("2", 3),
    ]
    assert objectives[0].key_procedure == "Monthly reconciliation"


def test_reads_separate_objective_number_and_text_from_provided_template() -> None:
    objectives = read_rcm_objectives(_provided_template_bytes())

    assert len(objectives) == 1
    assert objectives[0].objective_no == "1"
    assert objectives[0].control_objective == (
        "Bank accounts are reconciled and independently reviewed."
    )
    assert objectives[0].key_procedure == "Bank reconciliation"


def test_duplicate_objective_error_lists_all_worksheet_rows() -> None:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Risk Matrix"
    worksheet.append(
        ["Control objective No.", "Control objective", "Key Procedure"]
    )
    worksheet.append([1, "Cash is reconciled.", "Prepare reconciliation"])
    worksheet.append([2, "Payments are approved.", "Review approval"])
    worksheet.append([1, "Cash balances are reviewed.", "Review balances"])
    output = BytesIO()
    workbook.save(output)

    with pytest.raises(ValueError) as exc_info:
        read_rcm_objectives(output.getvalue())

    assert str(exc_info.value) == (
        "RCM 工作表“Risk Matrix”存在重复控制目标编号：1（第 2, 4 行）。"
        "请在工作簿中为每个控制目标设置唯一编号后重新上传；"
        "系统不会自动合并或跳过重复项。"
    )


def test_exports_to_matching_columns_in_provided_template() -> None:
    analysis = RCMRootAnalysis(
        results=[
            RCMRowAnalysis(
                objective_no="1",
                current_control_activities="财务人员每月编制银行对账，经理复核。",
                control_frequency="每月",
                walkthrough_document="受访者说明每月完成对账并由经理复核。",
                control_gap="无",
                deficiency="无",
                is_deficiency=False,
                reference="00:01:10-00:01:25",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=70,
                        end=85,
                        quote="每月编制银行对账，经理复核",
                    )
                ],
            )
        ]
    )

    exported = export_workpaper(_provided_template_bytes(), analysis)
    worksheet = load_workbook(BytesIO(exported))["Sheet"]

    assert worksheet["C2"].value == 1
    assert worksheet["D2"].value == (
        "Bank accounts are reconciled and independently reviewed."
    )
    assert worksheet["E2"].value == "1. 财务人员每月编制银行对账，经理复核。"
    assert worksheet["F2"].value == "每月"
    # Walkthrough document 由审计员手工填写，系统不写入 AI 内容。
    assert worksheet["G2"].value is None
    assert worksheet["H2"].value == "无"
    assert worksheet["I2"].value == "无"
    assert worksheet["J2"].value == "interview.wav：00:00:55–00:01:40"


def test_export_preserves_template_and_highlights_deficiency() -> None:
    source = _workbook_bytes()
    exported = export_workpaper(source, _analysis())
    workbook = load_workbook(BytesIO(exported))
    worksheet = workbook["RCM"]

    assert worksheet["K2"].value == "1. 每月编制银行对账。"
    assert worksheet["L2"].value == "每月"
    # M 列 = Walkthrough document，由审计员手工填写，系统不写入 AI 内容。
    assert worksheet["M2"].value is None
    assert worksheet["N2"].value == "未提及复核证据。"
    assert worksheet["O2"].value == "复核控制未获访谈证据支持。"
    assert worksheet["P2"].value == "interview.wav：00:00:55–00:01:40"
    assert worksheet["O2"].fill.fgColor.rgb == "00FADBD8"
    assert worksheet["O2"].font.bold is True
    assert worksheet["O2"].font.italic == worksheet["B2"].font.italic
    assert worksheet["O3"].value == "无"
    assert worksheet["O3"].fill.fill_type is None
    assert worksheet["K1"].value == "Current Control Activities"
    assert worksheet["L1"].value == "Frequency of control activities"
    assert worksheet["N1"].value == "Control gap noted"


def test_rejects_workbook_without_control_objective_header() -> None:
    workbook = Workbook()
    workbook.active.append(["Name", "Procedure"])
    output = BytesIO()
    workbook.save(output)

    with pytest.raises(ValueError, match="Could not find"):
        read_rcm_objectives(output.getvalue())


def test_rejects_workbook_without_key_procedure_header() -> None:
    workbook = Workbook()
    workbook.active.append(["Control objective"])
    workbook.active.append(["1. Authorization"])
    output = BytesIO()
    workbook.save(output)

    with pytest.raises(ValueError, match="Could not find a 'Key Procedure'"):
        read_rcm_objectives(output.getvalue())


def test_export_allows_partial_analysis_and_preserves_untouched_rows() -> None:
    workbook = load_workbook(BytesIO(_workbook_bytes()))
    workbook["RCM"]["J3"] = "上一轮已有结论"
    source = BytesIO()
    workbook.save(source)
    partial = RCMRootAnalysis(results=[_analysis().results[0]])

    exported = export_workpaper(source.getvalue(), partial)
    worksheet = load_workbook(BytesIO(exported))["RCM"]

    assert worksheet["O2"].value == "复核控制未获访谈证据支持。"
    assert worksheet["J3"].value == "上一轮已有结论"


def test_export_with_no_retained_findings_preserves_workbook_contents() -> None:
    source = _workbook_bytes()

    exported = export_workpaper(source, RCMRootAnalysis(results=[]))
    workbook = load_workbook(BytesIO(exported))
    worksheet = workbook["RCM"]

    assert worksheet["J2"].value == "Existing template value"
    assert worksheet["J3"].value is None
    assert "__MTA_EXPORT_HISTORY__" in workbook.sheetnames


def test_export_rejects_duplicate_analysis_identifiers() -> None:
    duplicate = RCMRootAnalysis(results=[_analysis().results[0], _analysis().results[0]])

    with pytest.raises(ValueError, match="duplicate control objective identifiers"):
        export_workpaper(_workbook_bytes(), duplicate)


def test_manual_review_override_requires_note_and_records_audit_entry() -> None:
    result = _analysis().results[0].model_copy(
        update={
            "objective_no": "1",
            "validation_warning": "该目标结论未通过录音证据或状态校验",
            "manual_review_override": True,
            "manual_review_note": "已回听录音并核对受访者回答，接受该警告。",
        }
    )
    exported = export_workpaper(
        _provided_template_bytes(), RCMRootAnalysis(results=[result])
    )
    workbook = load_workbook(BytesIO(exported))
    worksheet = workbook["__MTA_MANUAL_REVIEW__"]

    assert worksheet.sheet_state == "hidden"
    assert worksheet["A3"].value == "1"
    assert worksheet["C3"].value == "已回听录音并核对受访者回答，接受该警告。"
    assert worksheet["D3"].value == "该目标结论未通过录音证据或状态校验"


def test_manual_review_override_requires_a_reviewer_note() -> None:
    result = _analysis().results[0].model_copy(
        update={"objective_no": "1", "validation_warning": "校验警告", "manual_review_override": True}
    )

    with pytest.raises(ValueError, match="requires a reviewer note"):
        export_workpaper(_provided_template_bytes(), RCMRootAnalysis(results=[result]))


def test_export_writes_source_quote_snippets_column() -> None:
    analysis = _analysis_for_objective("1", "每月编制银行对账。")
    analysis.results[0].source_quote_snippets = [
        "每月编制银行对账。",
        "每月编制银行对账。",
        "重复应去重",
    ]

    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    column = _review_column(sheet, "Source Quote Snippets")

    assert sheet.cell(2, column).value == (
        "1. 「每月编制银行对账。」\n"
        "2. 「重复应去重」"
    )


def test_export_numbers_control_activities_lines() -> None:
    analysis = _analysis_for_objective("1", "第一项控制\n第二项控制\n第一项控制")
    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    column = _review_column(sheet, "Current Control Activities")
    assert sheet.cell(2, column).value == "1. 第一项控制\n2. 第二项控制"


def test_export_attaches_each_activity_to_matching_reference_ranges() -> None:
    analysis = _analysis_for_objective(
        "1",
        "编制银行对账\n经理复核银行对账",
    )
    analysis.results[0].evidence = [
        EvidenceReference(
            source_id="recording-1",
            source_name="interview.wav",
            start=70,
            end=75,
            quote="编制银行对账",
        ),
        EvidenceReference(
            source_id="recording-1",
            source_name="interview.wav",
            start=120,
            end=125,
            quote="经理复核银行对账",
        ),
    ]

    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    column = _review_column(sheet, "Current Control Activities")
    value = sheet.cell(2, column).value

    analysis.results[0].activity_points = [
        ActivityPoint(activity_id="A1", text="1. 编制银行对账", evidence_ids=["E1"]),
        ActivityPoint(activity_id="A2", text="2. 经理复核银行对账", evidence_ids=["E2"]),
    ]
    analysis.results[0].evidence[0].evidence_id = "E1"
    analysis.results[0].evidence[1].evidence_id = "E2"
    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    value = sheet.cell(2, column).value

    assert "1. 编制银行对账 [interview.wav：00:00:55–00:01:30]" in value
    assert "2. 经理复核银行对账 [interview.wav：00:01:45–00:02:20]" in value


def test_export_numbers_single_control_activity_line() -> None:
    analysis = _analysis_for_objective("1", "只有一项控制")
    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    column = _review_column(sheet, "Current Control Activities")
    assert sheet.cell(2, column).value == "1. 只有一项控制"


def _review_column(worksheet, header: str) -> int:
    for header_row in range(1, min(worksheet.max_row, 50) + 1):
        for column in range(1, worksheet.max_column + 1):
            if str(worksheet.cell(header_row, column).value or "").strip() == header:
                return column
    raise AssertionError(f"header {header!r} not found")


def test_export_writes_review_status_inline_without_quoted_evidence() -> None:
    analysis = RCMRootAnalysis(
        results=[
            RCMRowAnalysis(
                objective_no="1.1",
                current_control_activities="每月完成对账",
                control_frequency="每月",
                walkthrough_document="每月完成对账",
                control_gap="",
                deficiency="",
                is_deficiency=False,
                reference="",
            )
        ]
    )

    exported = export_workpaper(_workbook_bytes(), analysis)
    workbook = load_workbook(BytesIO(exported))

    assert "待复核清单" not in workbook.sheetnames
    sheet = workbook["RCM"]
    status_col = _review_column(sheet, "Evidence Review Status")
    issue_col = _review_column(sheet, "Evidence Review Issue")
    assert sheet.cell(2, status_col).value == "待人工复核"
    assert "缺少可回听的录音证据" in str(sheet.cell(2, issue_col).value)


def test_inline_review_columns_record_sanitizer_issues() -> None:
    analysis = _analysis_for_objective("1", "每月编制银行对账。")
    exported = export_workpaper(
        _provided_template_bytes(),
        analysis,
        [
            {
                "objective_no": "1",
                "control_objective": "Bank accounts are reconciled and independently reviewed.",
                "problems": ["原话片段与引文不一致"],
            }
        ],
    )
    workbook = load_workbook(BytesIO(exported))
    sheet = workbook["Sheet"]
    status_col = _review_column(sheet, "Evidence Review Status")
    issue_col = _review_column(sheet, "Evidence Review Issue")

    assert sheet.cell(2, status_col).value == "待人工复核"
    assert "原话片段与引文不一致" in str(sheet.cell(2, issue_col).value)


def test_inline_review_marks_manual_override_as_released() -> None:
    analysis = _analysis_for_objective("1", "每月编制银行对账。")
    analysis.results[0] = analysis.results[0].model_copy(
        update={
            "manual_review_override": True,
            "manual_review_note": "已人工核对录音，确认结论成立。",
            "validation_warning": "原结论证据不足",
        }
    )
    exported = export_workpaper(_provided_template_bytes(), analysis)
    sheet = load_workbook(BytesIO(exported))["Sheet"]
    status_col = _review_column(sheet, "Evidence Review Status")
    suggestion_col = _review_column(sheet, "Review Suggestion")

    assert sheet.cell(2, status_col).value == "已放行"
    assert "已人工核对录音" in str(sheet.cell(2, suggestion_col).value)


def test_follow_up_export_appends_analysis_without_replacing_prior_round() -> None:
    first_export = export_workpaper(_provided_template_bytes(), _analysis_for_objective("1", "第一轮访谈"))
    second_export = export_workpaper(first_export, _analysis_for_objective("1", "第二轮访谈"))
    worksheet = load_workbook(BytesIO(second_export))["Sheet"]

    # Walkthrough document 列由审计员手工填写，系统不写入也不追加 AI 内容。
    assert worksheet["G2"].value is None
    # 其他列仍按批次追加。
    assert "第一轮访谈" in worksheet["E2"].value
    assert "第二轮访谈" in worksheet["E2"].value
    assert "【访谈批次 2】" in worksheet["E2"].value


def test_export_includes_evidence_recording_and_time_range_in_reference() -> None:
    analysis = _analysis_for_objective("1", "月度银行对账")
    analysis.results[0].evidence = [
        EvidenceReference(
            source_id="recording-1",
            source_name="interview.wav",
            start=12,
            end=18,
            quote="月度银行对账",
        )
    ]

    exported = export_workpaper(_provided_template_bytes(), analysis)
    worksheet = load_workbook(BytesIO(exported))["Sheet"]

    assert worksheet["J2"].value == "interview.wav：00:00:00–00:00:33"


def test_reference_merges_close_intervals_and_formats_clock() -> None:
    row = RCMRowAnalysis(
        objective_no="1",
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        evidence=[
            EvidenceReference(
                source_id="rec-1", source_name="A.wav", start=1230, end=1235, quote="q1"
            ),
            EvidenceReference(
                source_id="rec-1", source_name="A.wav", start=1236, end=1240, quote="q2"
            ),
            EvidenceReference(
                source_id="rec-1", source_name="A.wav", start=1241, end=1244, quote="q3"
            ),
            EvidenceReference(
                source_id="rec-1", source_name="A.wav", start=1270, end=1275, quote="q4"
            ),
            EvidenceReference(
                source_id="rec-1", source_name="A.wav", start=1400, end=1405, quote="q5"
            ),
            EvidenceReference(
                source_id="rec-2", source_name="B.wav", start=88, end=92, quote="q6"
            ),
        ],
    )

    reference = _reference_with_sources(row)

    # A.wav: 30s gap (1244->1270) merges under the 60s rule; 156s gap (1275->1400) stays separate.
    # 每段显示区间前后各扩 15s 缓冲。
    assert reference == (
        "A.wav：00:20:15–00:21:30；00:23:05–00:23:40\n"
        "B.wav：00:01:13–00:01:47"
    )


def _analysis_for_objective(objective_no: str, text: str) -> RCMRootAnalysis:
    return RCMRootAnalysis(
        results=[
            RCMRowAnalysis(
                objective_no=objective_no,
                current_control_activities=text,
                control_frequency="每月",
                walkthrough_document=text,
                control_gap="",
                deficiency="无",
                is_deficiency=False,
                reference="",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=1,
                        end=2,
                        quote=text,
                    )
                ],
            )
        ]
    )
