"""Приём VAG-отчётов: POST /api/vag/report (device-Bearer) и чтение списка."""
import json

import pytest


@pytest.fixture()
def reports_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_VAG_REPORTS_DIR", str(tmp_path))
    return tmp_path


def test_build_record_normalizes_unknown_kind():
    from api import route_vag

    rec = route_vag.build_record({"kind": "НЕВЕДОМОЕ", "report": "текст"})
    assert rec["kind"] == "scan"
    assert rec["report"] == "текст"
    assert rec["id"]


def test_build_record_truncates_oversized_report():
    from api import route_vag

    rec = route_vag.build_record({"report": "x" * (route_vag.MAX_REPORT_CHARS + 500)})
    assert len(rec["report"]) == route_vag.MAX_REPORT_CHARS


def test_build_record_serializes_modules_and_dtcs():
    from api import route_vag

    rec = route_vag.build_record(
        {
            "kind": "faults",
            "platform": "Golf 4 / Bora",
            "carInfo": "Golf 4 1.8 AGN",
            "moduleName": "Двигатель",
            "moduleAddress": 1,
            "modules": [
                {
                    "address": 1,
                    "name": "Двигатель",
                    "protocol": "KWP1281",
                    "partNumber": "06A906018",
                    "dtcs": [
                        {
                            "code": "00515",
                            "obd": "P1340",
                            "status": "Активная",
                            "description": "Датчик распредвала",
                        }
                    ],
                }
            ],
            "dtcs": [{"code": "00515", "status": "Активная"}],
        }
    )
    assert rec["kind"] == "faults"
    assert rec["module_address"] == 1
    assert rec["modules"][0]["dtcs"][0]["code"] == "00515"
    assert rec["dtcs"][0]["status"] == "Активная"


def test_build_record_handles_garbage_input():
    from api import route_vag

    rec = route_vag.build_record(
        {
            "modules": "не список",
            "dtcs": [None, 5, {"code": 123}],
            "moduleAddress": "не число",
        }
    )
    assert rec["modules"] == []
    assert rec["module_address"] == 0
    assert rec["dtcs"] == [{"code": "123", "obd": "", "status": "", "description": ""}]


def test_save_record_writes_json_and_txt(reports_dir):
    from api import route_vag

    rec = route_vag.build_record(
        {
            "kind": "scan",
            "platform": "Golf 4 / Bora",
            "carInfo": "Golf 4",
            "moduleName": "",
            "report": "Блоков найдено: 3",
        },
        now=1765000000.0,
    )
    paths = route_vag.save_record(rec)

    from pathlib import Path

    json_file = Path(paths["json_path"])
    txt_file = Path(paths["txt_path"])
    assert json_file.is_file()
    assert txt_file.is_file()
    data = json.loads(json_file.read_text(encoding="utf-8"))
    assert data["kind"] == "scan"
    assert data["report"] == "Блоков найдено: 3"
    text = txt_file.read_text(encoding="utf-8")
    assert "VAG ОТЧЁТ" in text
    assert "Блоков найдено: 3" in text
    assert "Golf 4" in text


def test_list_and_read_reports(reports_dir):
    from api import route_vag

    for i in range(3):
        rec = route_vag.build_record(
            {"kind": "scan", "report": f"отчёт {i}"}, now=1765000000.0 + i
        )
        route_vag.save_record(rec)

    listing = route_vag.list_reports()
    assert len(listing) == 3
    assert all("id" in item for item in listing)

    first_id = listing[0]["id"]
    full = route_vag.read_report(first_id)
    assert full is not None
    assert full["id"] == first_id


def test_read_report_rejects_path_traversal(reports_dir):
    from api import route_vag

    for bad in ("../../etc/passwd", "", "..", "/root/.hermes/.env"):
        assert route_vag.read_report(bad) is None


def test_list_reports_empty_when_dir_missing(tmp_path, monkeypatch):
    from api import route_vag

    monkeypatch.setenv("HERMES_VAG_REPORTS_DIR", str(tmp_path / "нет-такого"))
    assert route_vag.list_reports() == []


def test_vag_report_path_is_in_native_bearer_allowlist():
    import api.auth as auth

    assert "/api/vag/report" in auth.NATIVE_BEARER_EXACT_PATHS
    assert "/api/vag/report" not in auth.PUBLIC_PATHS
