from io import BytesIO

from openpyxl import Workbook

from backend.rcm_workbook import read_rcm_objectives


def _workbook_with_identifiers(identifiers: list[str]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RCM"
    worksheet.append(["Control objective No.", "Control objective", "Key Procedure"])
    for identifier in identifiers:
        worksheet.append(
            [identifier, f"Objective for {identifier}.", "Prepare control"]
        )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_reads_alternative_objective_identifier_formats() -> None:
    objectives = read_rcm_objectives(
        _workbook_with_identifiers(
            ["RC-007-1", "A.1.2", "三", "IV", "10.2.1", "CO-1"]
        )
    )

    assert [item.objective_no for item in objectives] == [
        "RC-007-1",
        "A.1.2",
        "三",
        "IV",
        "10.2.1",
        "CO-1",
    ]


def test_identifier_falls_back_to_the_full_cell_text_when_no_prefix_matches() -> None:
    objectives = read_rcm_objectives(
        _workbook_with_identifiers(["没有编号的控制目标", "无编号目标二"])
    )

    assert [item.objective_no for item in objectives] == [
        "没有编号的控制目标",
        "无编号目标二",
    ]
