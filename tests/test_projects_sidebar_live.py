"""Sidebar «Проекты» читает живой список из дашборда, а не хардкод.

Раньше в static/index.html лежал захардкоженный блок «Мониторинг сервисов» с
тремя проектами («Квартал», «Альпен», «Квиз-Дуэль») и зелёными точками,
вписанными статикой. Он не обновлялся никогда: новый проект появлялся только в
iframe ниже, а в баре висели всё те же три строки.

Контракт под тестом:
  - в панели больше нет захардкоженных имён и статических точек состояния;
  - есть контейнер, который заполняет JS;
  - загрузчик берёт данные из /dashboard/api/metrics (единый источник с iframe);
  - имена и состояния приходят из ответа, а не из разметки.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "static" / "index.html"
PANELS = ROOT / "static" / "panels.js"


def _panel_block() -> str:
    """HTML-фрагмент панели panelProjects."""
    html = INDEX.read_text(encoding="utf-8")
    start = html.index('id="panelProjects"')
    # Панель кончается комментарием следующей панели.
    end = html.index("<!-- Music (Player) panel -->", start)
    return html[start:end]


def test_no_hardcoded_project_names_in_panel():
    """Имена проектов больше не вписаны в разметку панели."""
    block = _panel_block()
    for name in ("Квартал", "Альпен", "Квиз-Дуэль"):
        assert name not in block, (
            f"{name!r} всё ещё захардкожен в panelProjects — бар снова начнёт "
            "отставать от дашборда"
        )


def test_no_static_status_dots_in_panel():
    """Зелёные точки не вписаны статикой: состояние приходит из метрик."""
    block = _panel_block()
    assert "#10b981" not in block, (
        "статическая зелёная точка в разметке: статус проекта должен приходить "
        "из /dashboard/api/metrics"
    )


def test_panel_has_container_for_live_list():
    """Есть контейнер, который заполняет загрузчик."""
    block = _panel_block()
    assert 'id="projectsSidebarList"' in block


def test_loader_reads_dashboard_metrics():
    """Бар и iframe читают один источник — тот же дашборд."""
    js = PANELS.read_text(encoding="utf-8")
    assert "function loadProjectsSidebar" in js
    assert "/dashboard/api/metrics" in js
    assert "projectsSidebarList" in js


def test_refresh_button_updates_both_areas():
    """Кнопка «Обновить» обновляет бар и iframe, а не только iframe."""
    html = INDEX.read_text(encoding="utf-8")
    block = _panel_block()
    assert "refreshProjectsPanel()" in block
    js = PANELS.read_text(encoding="utf-8")
    assert "function refreshProjectsPanel" in js
    # Внутри неё обновляются обе области.
    idx = js.index("function refreshProjectsPanel")
    body = js[idx:idx + 300]
    assert "loadProjectsSidebar()" in body
    assert "reloadProjectsFrame()" in body


def test_loader_renders_names_and_state_from_payload():
    """Имя и состояние берутся из ответа дашборда, а не из констант."""
    js = PANELS.read_text(encoding="utf-8")
    assert "s.title" in js or "s.name" in js
    assert "client_url" in js, "NFC-проекты должны давать ссылку на метку клиента"


def test_loader_handles_unavailable_dashboard():
    """Сбой дашборда не выдаётся за пустой список проектов."""
    js = PANELS.read_text(encoding="utf-8")
    idx = js.index("async function loadProjectsSidebar")
    body = js[idx:idx + 2200]
    assert "catch" in body
    assert "Дашборд недоступен" in body


def test_panel_opens_sidebar_loader_on_switch():
    """Открытие панели запускает загрузку бара."""
    js = PANELS.read_text(encoding="utf-8")
    # Именно блок открытия панели (ensureEmbeddedFrame), а не сравнение в layout.
    idx = js.index("window.ensureEmbeddedFrame('dashboard')")
    body = js[idx:idx + 400]
    assert "loadProjectsSidebar" in body, (
        "switchPanel('projects') должен запускать loadProjectsSidebar, иначе бар "
        "останется с плейсхолдером «Загрузка…»"
    )


def test_desktop_falls_back_to_prod_metrics():
    """Десктоп без локального дашборда берёт данные с боевого сервера.

    Локальный пак дашборд не монтирует (он Linux-only: systemctl, /proc, /root),
    поэтому список проектов там должен приходить с marscore.ru, иначе панель
    навсегда останется с «Дашборд недоступен».
    """
    js = PANELS.read_text(encoding="utf-8")
    assert "PROJECTS_METRICS_URLS" in js
    idx = js.index("PROJECTS_METRICS_URLS = [")
    block = js[idx:idx + 200]
    assert "/dashboard/api/metrics" in block, "локальный источник должен быть первым"
    assert "https://marscore.ru/dashboard/api/metrics" in block, (
        "фолбэк на боевой сервер обязателен: на десктопе локального дашборда нет"
    )


def test_loader_iterates_sources_until_one_answers():
    """Загрузчик перебирает источники, а не падает на первом сбое."""
    js = PANELS.read_text(encoding="utf-8")
    idx = js.index("async function loadProjectsSidebar")
    body = js[idx:idx + 1200]
    assert "for (const url of PROJECTS_METRICS_URLS)" in body
    assert "continue" in body
