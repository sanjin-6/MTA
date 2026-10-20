import json
from io import BytesIO

import pytest
from openpyxl import Workbook

from backend.rcm_history import (
    parse_historical_rcm,
    read_rcm_objectives_from_csv,
)


def _historical_xlsx() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "RCM"
    worksheet.append(
        [
            "Control objective No.",
            "Control objective",
            "Key Procedure",
            "Current Control Activities",
            "Deficiency",
        ]
    )
    worksheet.append(
        [
            1,
            "Bank accounts are reconciled and reviewed.",
            "Bank reconciliation",
            "每月编制银行对账",
            "无",
        ]
    )
    worksheet.append(
        [
            2,
            "Payments are authorized.",
            "Manager approval",
            "经理审批付款",
            "缺少审批证据",
        ]
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _historical_csv() -> bytes:
    return (
        "Control objective No.,Control objective,Key Procedure,Deficiency\n"
        "1,Bank accounts are reconciled.,Bank reconciliation,无\n"
        "2,Payments are authorized.,Manager approval,缺少审批证据\n"
    ).encode("utf-8")


def test_parse_historical_xlsx_returns_structured_json() -> None:
    parsed = json.loads(parse_historical_rcm(_historical_xlsx(), "history.xlsx"))

    assert parsed["filename"] == "history.xlsx"
    assert parsed["tables"][0]["sheet"] == "RCM"
    rows = parsed["tables"][0]["rows"]
    assert rows[0]["Control objective No."] == "1"
    assert rows[0]["Deficiency"] == "无"
    assert rows[1]["Deficiency"] == "缺少审批证据"


def test_parse_historical_csv_returns_structured_json() -> None:
    parsed = json.loads(parse_historical_rcm(_historical_csv(), "history.csv"))

    assert parsed["tables"][0]["sheet"] == "csv"
    assert parsed["tables"][0]["rows"][1]["Key Procedure"] == "Manager approval"


def test_parse_historical_rejects_unsupported_file_type() -> None:
    with pytest.raises(ValueError, match=".xlsx 或 .csv"):
        parse_historical_rcm(b"not a table", "history.txt")


def test_read_rcm_objectives_from_csv() -> None:
    objectives = read_rcm_objectives_from_csv(_historical_csv())

    assert [item.objective_no for item in objectives] == ["1", "2"]
    assert objectives[0].control_objective == "Bank accounts are reconciled."
    assert objectives[0].key_procedure == "Bank reconciliation"


def test_read_rcm_objectives_from_csv_requires_control_objective_column() -> None:
    csv_content = "Procedure,Owner\nB1,Alice\n".encode("utf-8")

    with pytest.raises(ValueError, match="Control objective"):
        read_rcm_objectives_from_csv(csv_content)
