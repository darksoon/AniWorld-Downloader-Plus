"""UI v2 library page: header, status chips and links to the series page."""

from pathlib import Path

STATIC = (
    Path(__file__).resolve().parents[1] / "src" / "aniworld_plus" / "web" / "static"
)


def test_the_library_page_loads_its_v2_assets(client):
    html = client.get("/library").get_data(as_text=True)
    assert "mf/v2-library.css" in html
    assert "i18n/library.de.js" in html
    assert (STATIC / "mf" / "v2-library.css").is_file()
    assert (STATIC / "i18n" / "library.de.js").is_file()


def test_the_header_keeps_every_action(client):
    html = client.get("/library").get_data(as_text=True)
    for marker in (
        'id="libraryHeadSummary"',
        'id="libraryCheckBtn"',
        'id="libraryQueueAllBtn"',
        'id="libraryRefresh"',
        'id="libraryViewSwitch"',
        'data-view="grid"',
        'data-view="list"',
        'id="libraryCheckPanel"',
        'id="libraryCheckReport"',
        'id="libraryTree"',
        'id="libDetailOverlay"',
    ):
        assert marker in html, marker


def test_the_check_report_sits_below_the_grid(client):
    html = client.get("/library").get_data(as_text=True)
    assert html.index('id="libraryGrid"') < html.index('id="libraryCheckPanel"')


def test_download_all_missing_reuses_the_confirmed_flow():
    js = (STATIC / "library.js").read_text(encoding="utf-8")
    # the header button goes through the same handler as the report button,
    # which fetches the preview and asks before anything is queued
    assert "handleCheckAction(queueAllBtn)" in js
    assert 'apiFetch("/api/library/queue-all-missing")' in js
    assert "window.confirm(question)" in js
    # it runs in the background on the server, the page follows its progress
    assert "/api/library/queue-all-missing/start" in js
    assert "/api/library/queue-all-missing/status" in js


def test_checked_cards_link_to_the_series_page():
    js = (STATIC / "mf" / "library_grid.js").read_text(encoding="utf-8")
    assert (
        "/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent("
        in js
    )
    for kind in ("complete", "missing", "waiting", "problem"):
        assert f'kind: "{kind}"' in js


def test_the_tiles_the_filter_box_and_the_side_panel_are_there(client):
    html = client.get("/library").get_data(as_text=True)
    for marker in (
        'id="libraryTiles"',
        'id="libraryFilterBtn"',
        'id="libraryFilterBox" hidden',
        'id="libSide"',
        "library_side.js",
    ):
        assert marker in html, marker
    # every filter is still there, behind the button
    box = html[html.index('id="libraryFilterBox"') : html.index('id="libraryTiles"')]
    assert box.count("data-filter=") == 10
    assert 'id="libraryCheckScope"' in box and 'id="libraryViewSwitch"' in box


def test_the_saved_filter_is_read_after_its_names_exist():
    js = (STATIC / "mf" / "library_grid.js").read_text(encoding="utf-8")
    # the other way round the names are not there yet and nothing is restored
    assert js.index("const FILTER_KEYS") < js.index("filters: loadFilters()")
