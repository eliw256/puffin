# Unattended run report, 2026-11-27

Scope: the six items in Eli's instructions, done in order. Each one is committed on `m4-ui`,
not pushed or merged. I didn't verify any template, change any template's components, values or
citations, edit DECISIONS.md, pick a part, or start the MCP or UI steps.

## Commits

| Item | Commit | Summary |
|---|---|---|
| 1 | `679b12f` | `.gitignore`: `templates/**/docs/*.pdf`. `DS_usblc6-2.pdf` stays untracked. |
| 2 | `af7593c` | `part-unchosen` warning, plus a BOM "part not chosen" flag. |
| 3 | `2e77965` | Diode kinds pick their symbols (zener, Schottky). TVS is unchanged; see Q1. |
| 4 | `0ffb023` | M5 step 5: geometric and convention lint, run by the additions writer. |
| 5 | `88c16ec` | Signal-flow placement for blocks without a stored layout, plus two lint fixes. |
| 6 | `acd4dfa` | `docs/previews/usb-c-sink-before.png` and `usb-c-sink-after.png`. |

This report and the M5 as-built notes are in the commit after `acd4dfa`.

## Test results

- **Full suite** after item 5: **601 passed, 2 skipped**. That includes the browser e2e tests
  and every test that runs kicad-cli. The two skips are the zoomed-in tooltip checks for pins
  that scroll out of view; they predate this run.
- **Checks:** ruff check, ruff format and mypy are clean. svelte-check was not rerun: no
  frontend file changed.
- **New tests:**
  - `test_lint.py`: 13 tests, one per rule against hand-made fixture copies, plus the
    text-extent calibration against kicad-cli's SVG.
  - `test_additions.py`: diode symbols, lint errors blocking the write, signal-flow placement.
  - `test_passives.py`, `test_templates.py`, `test_validation.py`: `part-unchosen` and the BOM
    flag.

## What each item does

1. **PDFs ignored.** `git check-ignore` confirms the datasheet is covered.
2. **Part not chosen.**
   - Which parts count: a fitted generic part whose part definition gives `value` no unit, so
     `value` holds a part number (diodes, TVS, connectors), and has no value set.
   - Where it shows:
     - `puffin check` and every proposal's warnings, which the review panel already lists;
     - the BOM's new `flags` (`puffin show --bom` prints `[PART NOT CHOSEN]`);
     - the BOM lines `propose_template` returns.
   - Not flagged: resistors and capacitors (orderable by their values), and DNP parts (not
     ordered).
   - In the USB-C block, only D1 (the VBUS TVS) is flagged. The review panel has no separate
     BOM tab yet; that's step 7, the UI.
3. **Diode symbols.**
   - Kind zener places `Device:D_Zener`, kind Schottky places `Device:D_Schottky`. Both keep the
     pin numbering of `Device:D` (1 K, 2 A), checked against the KiCad 9.0.0 library.
   - A test places each with kicad-cli verification.
   - Kind tvs was **not** switched to `Device:D_TVS`; see Q1.
4. **Lint (step 5).** Severity follows M5_AUTHORING §d:
   - errors (block write-back): overlaps (symbol on symbol, text on text, text on a symbol body);
   - warnings: everything else.

   **Text extents:**
   - Model: (0.95 n + 0.45) × size wide, 1.45 × size tall.
   - Calibration: kicad-cli's SVG carries each text as stroked paths. Every text of the placed
     USB-C block lies inside its modelled box (0.15 mm tolerance), at no more than 2.5 times
     its area.
   - One finding during calibration: KiCad draws a field at (field angle + symbol angle). When
     that total is 180 or 270 degrees it swaps left and right to keep the text readable. Both
     the writer and the lint now follow that, measured on six test cases.
5. **Placement.** Signal flow, left to right:
   - the connector, with its CC pull-downs stacked under it;
   - protection (U4, plus the rail-to-ground parts D1 and C7);
   - the series resistors;
   - each chain's MCU-side parts (C5 and R8 for D+, C6 for D-), stacked under that chain's
     series resistor.

   Rows follow the connector's pins: VBUS, D-, D+. Orientation:
   - parts to ground stand vertical with the GND symbol below;
   - the pull-up stands with +3V3 on top;
   - series parts run with the connector side on the left.

   Size and lint: the block is about 148 × 135 mm, against a 367 × 88 mm row before. The writer
   refuses the write on any lint error; this placement has no errors and no warnings.
6. **Previews.** Both were rendered from the frozen fixture with VBUS=VBUS, GND=GND,
   DP=U1.GPIO20, DM=U1.GPIO19, VDD=+3V3. Before is commit `489062f`, after is `88c16ec`.
   kicad-cli verification passed both times, and ERC found no new violations either time.

## Lint findings on the two renders (final lint, nets and rails from the graph)

- **Before:** 0 errors, 8 warnings.
  - `power-orientation` ×7: six GND symbols and the +3V3 symbol were rotated to follow their
    pin, so they don't point down or up.
  - `decoupling-far` ×1: C7 sat 26.7 mm from the nearest VBUS pin.
- **After:** 0 errors, 0 warnings.

## Blocked or not done as written

- **Item 3, TVS symbol.** In KiCad 9.0.0, `Device:D_TVS` is the *bidirectional* TVS: pins
  A1/A2, with the description "Bidirectional transient-voltage-suppression diode". The stock
  `Device` library has no generic unidirectional TVS symbol; the unidirectional ones in the
  `Diode` library are specific parts. Placing `D_TVS` would draw the template's unidirectional
  VBUS TVS (cathode to VBUS) as bidirectional, so TVS stays on `Device:D` until you decide.
- **The block still doesn't fit on the fixture's A4 page** next to the existing circuit, so it
  goes off the page to the right, with a note. Making room would mean changing the page size or
  using a sub-sheet. Both are outside the rules and the root-sheet scope, so I didn't do either.

## Open questions for Eli

1. **TVS symbol:** which should a unidirectional generic TVS use?
   - (a) keep `Device:D`;
   - (b) `Device:D_Zener`, a common way to draw a unidirectional TVS;
   - (c) a project-local unidirectional TVS symbol;
   - (d) the chosen part's own symbol, once you pick the TVS.
2. **`part-unchosen` and DNP parts:** should a reserved (DNP) part with no part number also be
   flagged? Right now it isn't.
3. **Lint severities:** only overlaps block write-back, per §d. Should text touching a wire,
   wires through pins or off-grid items also block?
4. **Lint thresholds and scope:**
   - `decoupling-far` uses 25.4 mm and applies only to capacitors on supply rails.
   - `pin-side` applies only to pins typed input or output; most of this block's pins are
     passive or bidirectional.

   Adjust either if you want different rules.
5. **Placement deviation:** the MCU-side parts sit under their series resistor, not in a fourth
   column. That keeps the block roughly square, as asked: a fourth column made it about 2.2:1.
   C7 (bulk VBUS) is placed with protection because it sits between a rail and ground.
6. **U4's labels:** U4's pass-through pins (1/6 and 3/4) each get a label, so USB_DP_CONN and
   USB_DM_CONN appear on both sides. It's correct but redundant; your stored layout will settle
   it.
7. **Stray files:** `usb-preview.png` and `usb-preview.svg` in the repo root are untracked and
   were written at 11:59, before this run. They look like your own `--preview` output, so I
   left them alone.
