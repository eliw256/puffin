"""End-to-end browser tests (M4): the real server and the built UI, driven by Playwright.

Skipped, with the reason, when Playwright's Chromium isn't installed
(`uv run playwright install chromium`). The write-back round trip also needs kicad-cli.
"""

from __future__ import annotations

import shutil
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from puffin.kicad.export import find_kicad_cli
from puffin.mcp.service import PuffinService
from tests.conftest import PROJECT

playwright = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed")


def _chromium_installed() -> bool:
    try:
        with playwright.sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _chromium_installed(),
    reason="Chromium for Playwright missing: uv run playwright install chromium",
)
needs_kicad = pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")

TOKEN = "e2e-token"
HEADER = "fw/main/main/include/puffin_pins.h"


@dataclass
class UI:
    url: str
    root: Path
    path: Path


@pytest.fixture(scope="module")
def browser() -> Iterator[playwright.Browser]:
    """One Chromium per module, fully shut down afterwards: Playwright's sync API runs an
    event loop on this thread, which must not outlive these tests (async tests follow)."""
    with playwright.sync_playwright() as p:
        instance = p.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser: playwright.Browser) -> Iterator[playwright.Page]:
    context = browser.new_context()
    yield context.new_page()
    context.close()


@pytest.fixture
def ui(example_path: Path) -> Iterator[UI]:
    import uvicorn

    from puffin.web.server import create_app

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(example_path, TOKEN, port), log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield UI(f"http://127.0.0.1:{port}/#token={TOKEN}", example_path.parent, example_path)
    server.should_exit = True
    thread.join(timeout=5)


def open_ui(page: playwright.Page, ui: UI) -> None:
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(ui.url)
    page.wait_for_selector('g[data-pin="GPIO10"] .tag-bg')
    page.wait_for_selector(".live.on")


def drag(page: playwright.Page, source: str, target: str) -> None:
    tag = page.locator(f'g[data-pin="{source}"] .tag-bg').bounding_box()
    kinds = (".idle", ".stub", ".connected")  # how a pin line is drawn, by state
    line = page.locator(
        ", ".join(f'g[data-pin="{target}"] {k}' for k in kinds)
    ).first.bounding_box()
    assert tag and line
    x, y = tag["x"] + tag["width"] / 2, tag["y"] + tag["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.wait_for_timeout(400)  # pointer down selects and fetches legal pins
    page.mouse.move(x - 20, y - 20, steps=3)
    page.mouse.move(line["x"] + 1, line["y"] + line["height"] / 2, steps=6)
    page.mouse.up()


def test_drag_review_apply_puffin_only_updates_header(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    drag(page, "GPIO10", "GPIO4")
    review = page.locator('aside[aria-label="Review proposal"]')
    playwright.expect(review.locator("h2")).to_have_text(
        "Move U1.GPIO10 → GPIO4 (net IMU_CS; spi2.cs.imu)"
    )
    apply = review.get_by_role("button", name="Apply")
    playwright.expect(apply).to_be_disabled()  # the KiCad choice is required first
    review.get_by_text("Puffin only").click()
    review.get_by_role("button", name="Apply to puffin.yaml").click()
    playwright.expect(review).to_be_hidden()
    playwright.expect(page.locator(".toast")).to_contain_text("Regenerated")
    assert "IMU_CS: [U1.GPIO4, U3.CS]" in ui.path.read_text()
    assert "PUFFIN_SPI2_CS_IMU GPIO_NUM_4" in (ui.root / HEADER).read_text()
    playwright.expect(page.locator('g[data-pin="GPIO4"] .tag-text')).to_have_text("spi2 cs.imu")


def test_illegal_drop_is_refused_with_the_reason(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    before = ui.path.read_bytes()
    drag(page, "GPIO10", "EN")
    playwright.expect(page.locator(".toast.refused")).to_contain_text("EN can't carry spi2.cs")
    playwright.expect(page.locator('aside[aria-label="Review proposal"]')).to_have_count(0)
    assert ui.path.read_bytes() == before


def test_external_edit_appears_live(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    other = PuffinService(ui.path)  # an editor, the CLI, or Claude over MCP
    other.apply_edit(other.propose_edit([{"op": "rename_net", "old": "IMU_CS",
                                          "new": "CS_EXTERNAL"}])["proposal_id"])  # fmt: skip
    playwright.expect(page.locator('g[data-pin="GPIO10"] .net')).to_have_text(
        "CS_EXTERNAL", timeout=8000
    )


def test_stale_proposal_after_a_concurrent_mcp_edit(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    drag(page, "GPIO10", "GPIO4")
    review = page.locator('aside[aria-label="Review proposal"]')
    playwright.expect(review.get_by_text("Puffin only")).to_be_visible()
    mcp = PuffinService(ui.path)  # Claude over MCP, in another process
    mcp.apply_edit(mcp.propose_edit([{"op": "rename_net", "old": "IMU_SCK",
                                      "new": "SPI_CLK"}])["proposal_id"])  # fmt: skip
    playwright.expect(review.locator(".stale")).to_contain_text("no longer applies", timeout=8000)
    playwright.expect(review.get_by_role("button", name="Apply")).to_be_disabled()
    review.get_by_role("button", name="Propose again").click()
    playwright.expect(review.locator(".stale")).to_have_count(0)
    review.get_by_text("Puffin only").click()
    review.get_by_role("button", name="Apply to puffin.yaml").click()
    playwright.expect(review).to_be_hidden()
    text = ui.path.read_text()
    assert "SPI_CLK: [U1.GPIO12, U3.SCK]" in text and "IMU_CS: [U1.GPIO4, U3.CS]" in text


@needs_kicad
def test_acceptance_round_trip_with_kicad(page: playwright.Page, ui: UI) -> None:
    """M4 acceptance: move IMU CS with write-back, confirm, then reverse it in 'KiCad'
    (the schematic file is replaced as a KiCad save would), see drift live, import, clean."""
    open_ui(page, ui)
    schematic = ui.root / "hw/robot/robot.kicad_sch"
    drag(page, "GPIO10", "GPIO4")
    review = page.locator('aside[aria-label="Review proposal"]')
    review.get_by_text("Puffin + schematic").click()
    playwright.expect(review.locator(".verified")).to_be_visible(timeout=30000)
    review.get_by_role("button", name="Apply to puffin.yaml + schematic").click()
    playwright.expect(review).to_be_hidden(timeout=30000)
    assert "(at 48.26 85.09 180)" in schematic.read_text()  # the label moved to GPIO4
    assert "PUFFIN_SPI2_CS_IMU GPIO_NUM_4" in (ui.root / HEADER).read_text()

    page.get_by_role("button", name="Issues").click()
    page.get_by_role("button", name="Confirm", exact=True).click()
    playwright.expect(page.locator(".checks")).to_have_text("0 errors · 0 warnings", timeout=8000)

    shutil.copy(PROJECT.parent / "hw/robot/robot.kicad_sch", schematic)  # moved back in KiCad
    drift = page.locator(".drift")
    playwright.expect(drift).to_contain_text("schematic changed since last import", timeout=8000)
    drift.get_by_role("button", name="Import from KiCad…").click()
    importer = page.locator('aside[aria-label="Review KiCad import"]')
    playwright.expect(importer).to_contain_text("U1 spi2.cs.imu: GPIO4 → GPIO10", timeout=30000)
    importer.get_by_role("button", name="Apply import").click()
    playwright.expect(importer).to_be_hidden(timeout=30000)
    playwright.expect(page.locator(".checks")).to_have_text("0 errors · 0 warnings", timeout=8000)
    playwright.expect(drift).to_have_count(0)
    assert "PUFFIN_SPI2_CS_IMU GPIO_NUM_10" in (ui.root / HEADER).read_text()
    assert PuffinService(ui.path).check()["warnings"] == 0


SPI_BUS = "SPI2 ×4: IMU_CS, IMU_MISO, IMU_MOSI, IMU_SCK"  # noqa: RUF001 (the UI's real label)


def test_block_diagram_loads_elkjs_on_demand(page: playwright.Page, ui: UI) -> None:
    loaded: list[str] = []
    page.on("request", lambda request: loaded.append(request.url))
    open_ui(page, ui)
    assert not [u for u in loaded if "/assets/elkjs-" in u], "elkjs must not load with the pin map"
    page.get_by_role("button", name="Block diagram").click()
    playwright.expect(page.locator(".node")).to_have_count(3, timeout=10000)
    playwright.expect(page.get_by_role("button", name=SPI_BUS)).to_be_visible()
    assert [u for u in loaded if "/assets/elkjs-" in u], "elkjs should load when the view opens"
    page.get_by_role("button", name=SPI_BUS).click()
    page.get_by_role("button", name="Pin map").click()
    playwright.expect(page.locator(".highlight")).to_have_count(4)  # the bus's pins are outlined


def test_pin_states_render_assigned_connected_and_unused(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    playwright.expect(page.locator('g[data-pin="GPIO10"]')).to_have_attribute("data-family", "spi")
    playwright.expect(page.locator('g[data-pin="EN"]')).to_have_attribute(
        "data-family", "connected"
    )
    playwright.expect(page.locator('g[data-pin="EN"] line.connected')).to_have_count(1)
    playwright.expect(page.locator('g[data-pin="GPIO1"]')).to_have_attribute(
        "data-family", "unused"
    )
    playwright.expect(page.locator('g[data-pin="GPIO1"] line.idle')).to_have_count(1)
    page.get_by_label("Component").select_option("U3")
    for pin in ("SCK", "SDI", "SDO", "CS"):
        playwright.expect(page.locator(f'g[data-pin="{pin}"]')).to_have_attribute(
            "data-family", "spi"
        )
    playwright.expect(page.locator('g[data-pin="SCK"] rect.stub')).to_have_count(1)  # SPI swatch
    page.locator('g[data-pin="SCK"] .hit').click()
    playwright.expect(page.locator(".detail .family")).to_contain_text("SPI")


@pytest.mark.parametrize(
    "pin", ["GPIO10", "GPIO17", "3V3", "GND", "GPIO0"]
)  # left, right, top, bottom, flagged
def test_selection_encloses_the_whole_row_with_padding(
    page: playwright.Page, ui: UI, pin: str
) -> None:
    open_ui(page, ui)
    page.locator(f'g[data-pin="{pin}"] .hit').click()
    box = page.locator(f'rect.selection[data-for="{pin}"]').bounding_box()
    assert box
    parts = page.locator(
        f'g[data-pin="{pin}"] text, g[data-pin="{pin}"] .tag-bg, g[data-pin="{pin}"] .flag-box'
    )
    assert parts.count() >= 3
    for i in range(parts.count()):
        part = parts.nth(i).bounding_box()
        assert part, i
        margins = {
            "left": part["x"] - box["x"],
            "top": part["y"] - box["y"],
            "right": box["x"] + box["width"] - (part["x"] + part["width"]),
            "bottom": box["y"] + box["height"] - (part["y"] + part["height"]),
        }
        assert min(margins.values()) >= 6, (pin, parts.nth(i).text_content(), margins)


@pytest.mark.parametrize(
    "pin", ["GPIO10", "GPIO17", "3V3", "GND", "EN"]
)  # left, right, top, bottom
@pytest.mark.parametrize("zoom_in", [0, 2])
def test_tooltip_never_covers_pin_rows(
    page: playwright.Page, ui: UI, pin: str, zoom_in: int
) -> None:
    open_ui(page, ui)
    for _ in range(zoom_in):
        page.get_by_role("button", name="Zoom in").click()
    hit = page.locator(f'g[data-pin="{pin}"] .hit').bounding_box()
    wrap = page.locator(".wrap").bounding_box()
    assert hit and wrap
    if not wrap["y"] < hit["y"] + hit["height"] / 2 < wrap["y"] + wrap["height"]:
        pytest.skip(f"{pin} is scrolled out of the map at this zoom")
    page.mouse.move(hit["x"] + hit["width"] / 2, hit["y"] + hit["height"] / 2)
    tooltip = page.locator(".tooltip")
    tooltip.wait_for(state="visible")
    page.wait_for_function(
        "getComputedStyle(document.querySelector('.tooltip')).visibility === 'visible'"
    )
    tip = tooltip.bounding_box()
    assert tip
    rows = page.locator("g.pin[data-pin] .hit")
    for i in range(rows.count()):
        box = rows.nth(i).bounding_box()
        assert box
        # only the part of a row inside the map is visible; the map clips the rest
        x0, y0 = max(box["x"], wrap["x"]), max(box["y"], wrap["y"])
        x1 = min(box["x"] + box["width"], wrap["x"] + wrap["width"])
        y1 = min(box["y"] + box["height"], wrap["y"] + wrap["height"])
        if x1 <= x0 or y1 <= y0:
            continue
        row = {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}
        overlaps = (
            tip["x"] < row["x"] + row["width"]
            and row["x"] < tip["x"] + tip["width"]
            and tip["y"] < row["y"] + row["height"]
            and row["y"] < tip["y"] + tip["height"]
        )
        assert not overlaps, (pin, rows.nth(i).get_attribute("aria-label"), tip, row)


def test_tooltip_shows_the_pins_own_citation_in_full(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    for pin, location in [
        ("EN", "Table 3-1, pin 3 (EN)"),
        ("GPIO47", "Table 3-1, pin 24 (IO47), note c"),
    ]:
        hit = page.locator(f'g[data-pin="{pin}"] .hit').bounding_box()
        assert hit
        page.mouse.move(hit["x"] + hit["width"] / 2, hit["y"] + hit["height"] / 2)
        loc = page.locator(".tooltip .cite-loc")
        loc.wait_for(state="visible")
        assert loc.text_content() == f", {location}"
        tip, box = page.locator(".tooltip").bounding_box(), loc.bounding_box()
        assert tip and box
        assert box["x"] + box["width"] <= tip["x"] + tip["width"]  # not cut off
        assert loc.evaluate("e => e.scrollWidth <= e.clientWidth")  # not ellipsized
        page.mouse.move(2, 2)
        page.locator(".tooltip").wait_for(state="detached")


def test_tooltip_header_is_name_number_type(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    hit = page.locator('g[data-pin="EN"] .hit').bounding_box()
    assert hit
    page.mouse.move(hit["x"] + hit["width"] / 2, hit["y"] + hit["height"] / 2)
    head = page.locator(".tooltip .tip-head")
    head.wait_for(state="visible")
    assert head.text_content() == "EN · 3 · I"


def test_pin_legend_is_hidden_in_the_block_diagram(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    assert page.locator("footer.legend").is_visible()
    page.get_by_role("button", name="Block diagram").click()
    page.wait_for_selector(".blocks svg .node")
    assert page.locator("footer.legend").count() == 0
    page.get_by_role("button", name="Pin map").click()
    page.locator("footer.legend").wait_for(state="visible")


def test_loading_the_ui_requests_nothing_that_fails(page: playwright.Page, ui: UI) -> None:
    failed: list[str] = []
    page.on("response", lambda r: failed.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    open_ui(page, ui)
    page.wait_for_timeout(500)  # not "networkidle": the live event stream stays open
    assert failed == []
    # browsers fetch /favicon.ico unless the page names an icon; ours is inline
    href = page.locator('link[rel="icon"]').get_attribute("href")
    assert href and href.startswith("data:image/svg+xml,")


@needs_kicad
def test_import_review_adopts_passives(page: playwright.Page, ui: UI) -> None:
    open_ui(page, ui)
    schematic = ui.root / "hw/robot/robot.kicad_sch"
    schematic.write_bytes(schematic.read_bytes() + b"\n")  # a save in KiCad, no real change
    drift = page.locator(".drift")
    playwright.expect(drift).to_be_visible(timeout=8000)
    drift.get_by_role("button", name="Import from KiCad…").click()
    importer = page.locator('aside[aria-label="Review KiCad import"]')
    adopt = importer.get_by_label("Adopt passives (resistors, capacitors, diodes, connectors)")
    playwright.expect(adopt).to_be_visible(timeout=30000)
    adopt.check()
    playwright.expect(importer.locator(".adopted li")).to_have_count(7, timeout=30000)
    playwright.expect(importer).to_contain_text("R2 Device:R → generic/resistor on main")
    playwright.expect(importer).to_contain_text("(hidden fields, verified)")
    importer.get_by_role("button", name="Apply import").click()
    playwright.expect(importer).to_be_hidden(timeout=30000)
    assert schematic.read_text().count('(property "Puffin_Part" "generic/') == 7
