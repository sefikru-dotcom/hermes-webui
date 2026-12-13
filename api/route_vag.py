"""Приём отчётов VAG-диагностики с Android-клиента Марса.

Контракт: POST /api/vag/report с device-Bearer. Тело — JSON с человекочитаемым
отчётом и структурированными данными. Сервер сохраняет отчёт на диск
(JSON + TXT) и отдаёт идентификатор для последующего разбора.

Каталог хранения берётся из HERMES_VAG_REPORTS_DIR, по умолчанию
/root/data/vag_reports. Тесты подменяют переменную на mktemp.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

DEFAULT_REPORTS_DIR = "/root/data/vag_reports"
MAX_REPORT_CHARS = 400_000
MAX_LIST_ITEMS = 500

ALLOWED_KINDS = frozenset({"scan", "faults", "group", "connection", "log"})


def reports_dir() -> Path:
    raw = os.environ.get("HERMES_VAG_REPORTS_DIR") or DEFAULT_REPORTS_DIR
    return Path(raw)


def _safe_text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value[:limit]


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _report_id(now: float) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    return f"{stamp}_{int(now * 1000) % 1000:03d}"


def _slug(text: str, fallback: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-zа-яА-Я_-]+", "_", text or "")
    cleaned = cleaned.strip("_")
    return cleaned[:40] or fallback


def _serialize_dtcs(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "code": _safe_text(item.get("code"), 32),
                "obd": _safe_text(item.get("obd"), 32),
                "status": _safe_text(item.get("status"), 32),
                "description": _safe_text(item.get("description"), 300),
            }
        )
    return out


def _serialize_modules(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:MAX_LIST_ITEMS]:
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "address": _safe_int(item.get("address")),
                "name": _safe_text(item.get("name"), 120),
                "protocol": _safe_text(item.get("protocol"), 40),
                "partNumber": _safe_text(item.get("partNumber"), 60),
                "identification": _safe_text(item.get("identification"), 300),
                "coding": _safe_text(item.get("coding"), 120),
                "wsc": _safe_text(item.get("wsc"), 60),
                "dtcs": _serialize_dtcs(item.get("dtcs")),
            }
        )
    return out


def build_record(body: dict, *, now: float | None = None) -> dict:
    """Нормализует тело запроса в записываемый снимок отчёта."""
    now = time.time() if now is None else now
    kind = _safe_text(body.get("kind"), 24).strip().lower()
    if kind not in ALLOWED_KINDS:
        kind = "scan"
    report = _safe_text(body.get("report"), MAX_REPORT_CHARS)
    return {
        "id": _report_id(now),
        "received_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "received_ts": now,
        "kind": kind,
        "platform": _safe_text(body.get("platform"), 120),
        "car_info": _safe_text(body.get("carInfo"), 300),
        "module_name": _safe_text(body.get("moduleName"), 120),
        "module_address": _safe_int(body.get("moduleAddress")),
        "app_version": _safe_text(body.get("appVersion"), 60),
        "kline_method": _safe_text(body.get("klineMethod"), 40),
        "device_model": _safe_text(body.get("deviceModel"), 80),
        "generated_at": _safe_text(body.get("generatedAt"), 40),
        "modules": _serialize_modules(body.get("modules")),
        "dtcs": _serialize_dtcs(body.get("dtcs")),
        "groups": body.get("groups") if isinstance(body.get("groups"), list) else [],
        "report": report,
    }


def save_record(record: dict) -> dict:
    """Пишет JSON и читаемый TXT в каталог отчётов. Возвращает пути."""
    directory = reports_dir()
    directory.mkdir(parents=True, exist_ok=True)
    slug = _slug(record.get("kind", "scan"), "scan")
    base = f"{record['id']}_{slug}"
    json_path = directory / f"{base}.json"
    txt_path = directory / f"{base}.txt"

    json_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    header = [
        f"VAG ОТЧЁТ {record['id']}",
        f"Получен: {record['received_at']}",
        f"Тип: {record['kind']}",
    ]
    if record.get("car_info"):
        header.append(f"Авто: {record['car_info']}")
    if record.get("platform"):
        header.append(f"Платформа: {record['platform']}")
    if record.get("module_name"):
        header.append(f"Блок: {record['module_name']} (0x{record['module_address']:02X})")
    if record.get("app_version"):
        header.append(f"Версия приложения: {record['app_version']}")
    if record.get("kline_method"):
        header.append(f"K-line метод: {record['kline_method']}")
    body_text = record.get("report") or ""
    txt_path.write_text("\n".join(header) + "\n\n" + body_text + "\n", encoding="utf-8")

    return {
        "json_path": str(json_path),
        "txt_path": str(txt_path),
        "id": record["id"],
    }


def list_reports(limit: int = 50) -> list[dict]:
    directory = reports_dir()
    if not directory.is_dir():
        return []
    files = sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for path in files[: max(1, min(limit, 200))]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append(
            {
                "id": data.get("id") or path.stem,
                "received_at": data.get("received_at"),
                "kind": data.get("kind"),
                "platform": data.get("platform"),
                "module_name": data.get("module_name"),
                "modules_found": len(data.get("modules") or []),
                "dtc_count": len(data.get("dtcs") or []),
                "file": str(path),
            }
        )
    return out


def read_report(report_id: str) -> dict | None:
    directory = reports_dir()
    if not directory.is_dir() or not report_id:
        return None
    safe = re.sub(r"[^0-9A-Za-z_-]+", "", report_id)
    if not safe:
        return None
    for path in directory.glob(f"{safe}*.json"):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None
