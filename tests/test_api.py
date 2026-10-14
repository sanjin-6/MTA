import asyncio
from io import BytesIO

import httpx
from openpyxl import Workbook

from backend.main import app


async def _request(method: str, path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Key Procedure", "Control objective"])
    worksheet.append(["Manager review", "1. Approvals are authorized"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_health_endpoint() -> None:
    response = asyncio.run(_request("GET", "/health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_rcm_preview_endpoint() -> None:
    response = asyncio.run(
        _request(
            "POST",
            "/rcm/preview",
            files={
                "file": (
                    "sample.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    )

    assert response.status_code == 200
    assert response.json()["objectives"][0]["objective_no"] == "1"
    assert response.json()["objectives"][0]["key_procedure"] == "Manager review"


def test_rcm_preview_rejects_wrong_file_type() -> None:
    response = asyncio.run(
        _request(
            "POST",
            "/rcm/preview",
            files={"file": ("sample.csv", b"a,b", "text/csv")},
        )
    )

    assert response.status_code == 400
