"""The Library (PROTOCOL.md §5; docs/PROTOCOL_IMPLEMENTATION.md stages 1 and 2): index, search,
show, new, and the derived IDs of existing artifacts."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from puffin.cli.main import main
from puffin.evidence import IndexError_, NewItemError, build_index, new_item

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = Path(__file__).parent / "fixtures" / "templates"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A small repository: docs with decisions, a run report, a review, a board; a template."""
    (tmp_path / "docs" / "design").mkdir(parents=True)
    (tmp_path / "docs" / "DECISIONS.md").write_text(
        "# Decisions\n\n| § | Decision | Resolution |\n|---|---|---|\n"
        "| 11.4 | KiCad write-back (v1) | **Net labels plus symbol/pin changes.** |\n\n"
        "## M1 header format\n\n- Generated files are plain ASCII.\n"
    )
    (tmp_path / "docs" / "RUN_REPORT.md").write_text(
        "# Unattended run report, 2026-11-27\n\nDid six items.\n\n---\n\n"
        "# Run 2 report, 2026-11-27 (evening)\n\nESD441 on VBUS.\n"
    )
    (tmp_path / "docs" / "REVIEW.md").write_text(
        "# Review of run 4 (reviewer: Claude), 2026-11-29\n\nNothing approved yet.\n"
    )
    (tmp_path / "docs" / "design" / "board.md").write_text(
        "---\nid: BRD-2026-11-28\ntitle: Design board\nauthor: Eli\ndate: 2026-11-28\n---\n\n"
        "# Puffin Nov 28\n\n- puffin init should start a new project\n"
    )
    shutil.copytree(TEMPLATES, tmp_path / "templates")
    return tmp_path


def test_derived_ids_for_existing_artifacts(root: Path) -> None:
    index = build_index(root)
    assert index.counts() == {"BRD": 1, "DEC": 2, "REV": 1, "RUN": 2, "SRC": 4, "TPL": 1}
    dec = index.get("DEC-11.4")
    assert dec is not None and dec.title == "11.4 KiCad write-back (v1)"
    assert dec.body == "Net labels plus symbol/pin changes." and dec.anchor == "§11.4"
    assert index.get("DEC-m1-header-format") is not None
    assert index.get("RUN-2026-11-27-unattended-run-report") is not None
    run2 = index.get("RUN-2026-11-27-run-2-report-evening")
    assert run2 is not None and run2.body == "ESD441 on VBUS." and run2.date == "2026-11-27"
    assert index.get("REV-2026-11-29-review-of-run-4-reviewer-claude") is not None
    cite = index.get("SRC-test/usb-like#doc-a")
    assert cite is not None and cite.status == "read" and cite.links == ["TPL-test/usb-like"]
    assert cite.source == {"document": "Test Spec A rev 1", "location": "Table 1"}
    board = index.get("BRD-2026-11-28")
    assert board is not None and not board.derived and board.author == "Eli"
    assert all(i.derived for i in index.items.values() if i.id != "BRD-2026-11-28")


def test_pending_citations_are_marked(root: Path) -> None:
    path = root / "templates" / "test" / "usb-like" / "template.yaml"
    path.write_text(path.read_text().replace('location: "Table 1"', 'location: "TODO(verify)"'))
    cite = build_index(root).get("SRC-test/usb-like#doc-a")
    assert cite is not None and cite.status == "TODO(verify)"


def test_search_by_id_first_then_content(root: Path) -> None:
    index = build_index(root)
    hits = index.search("DEC-11.4")
    assert hits[0].item.id == "DEC-11.4"
    words = index.search("write-back symbol changes", 3)
    assert words and words[0].item.id == "DEC-11.4"
    assert "symbol/pin changes" in words[0].snippet
    assert index.search("") == []
    assert index.search("zzzzqqq") == []


def test_duplicate_ids_are_refused(root: Path) -> None:
    (root / "docs" / "copy.md").write_text("---\nid: BRD-2026-11-28\ntitle: Copy\n---\n\nx\n")
    with pytest.raises(IndexError_, match="duplicate Library ID BRD-2026-11-28"):
        build_index(root)


def test_new_item_uses_date_slug_ids_and_is_indexed(root: Path) -> None:
    path = new_item(root, "SRC", "TI ESD441 datasheet: points used", "Claude Code",
                    date="2026-11-29", links=["PRT-ti/esd441-dpy"],
                    document="TI SLVSH26C Rev. C", location="Table 4-1, p. 3")  # fmt: skip
    assert (
        path == root / "library" / "sources" / "SRC-2026-11-29-ti-esd441-datasheet-points-used.md"
    )
    item = build_index(root).get(path.stem)
    assert item is not None and not item.derived
    assert item.status == "TODO(verify)" and item.author == "Claude Code"
    assert item.source == {"document": "TI SLVSH26C Rev. C", "location": "Table 4-1, p. 3"}
    assert item.links == ["PRT-ti/esd441-dpy"]
    with pytest.raises(NewItemError, match="already exists"):
        new_item(root, "SRC", "TI ESD441 datasheet: points used", "x", date="2026-11-29")
    with pytest.raises(NewItemError, match="aren't created here"):
        new_item(root, "DEC", "a decision", "Claude Code")  # decisions are the engineer's
    with pytest.raises(NewItemError, match="title and an author"):
        new_item(root, "TST", "  ", "Claude Code")


def test_cli(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    r = ["--root", str(root)]
    assert main(["library", "index", *r]) == 0
    assert "items:" in capsys.readouterr().out
    assert main(["library", "show", "DEC-11.4", *r]) == 0
    out = capsys.readouterr().out
    assert "where: docs/DECISIONS.md (§11.4)  [derived ID]" in out
    assert main(["library", "search", "puffin init", *r, "--json"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert hits[0]["id"] == "BRD-2026-11-28"
    assert main(["library", "show", "NOPE-1", *r]) == 2
    capsys.readouterr()
    args = ["library", "new", "TST", "--title", "SPI capture on rev A", "--author", "Eli",
            "--date", "2026-12-01", *r]  # fmt: skip
    assert main(args) == 0
    assert "TST-2026-12-01-spi-capture-on-rev-a" in capsys.readouterr().out
    assert main(["library", "index", "--write", *r]) == 0
    lines = (root / "library" / "index.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["derived"] is True
    assert any(
        json.loads(line)["id"] == "TST-2026-12-01-spi-capture-on-rev-a" for line in lines[1:]
    )


def test_the_repository_library_builds() -> None:
    """The real repository: no duplicate IDs, and the evidence cited in reports resolves."""
    from puffin.cli.library import library_index

    index = library_index(REPO)
    for item_id in ("BRD-2026-11-28", "DEC-11.4", "TPL-puffin/usb-c-sink-usb2",
                    "SRC-puffin/usb-c-sink-usb2#pd-vsafe5v", "SRC-puffin/usb-c-sink-usb2/ti-esd441",
                    "PRT-ti/esd441-dpy"):  # fmt: skip
        assert index.get(item_id) is not None, item_id
    top = [h.item.id for h in index.search("USB-C VBUS ESD diode", 8)]
    assert "TPL-puffin/usb-c-sink-usb2" in top
