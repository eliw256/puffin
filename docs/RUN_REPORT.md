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

---

# Run 2 report, 2026-11-27 (evening)

Scope: Eli's four VBUS-protection items (TI ESD441), then the earlier follow-ups: branching,
off-grid as an error, and stored layouts. Everything is committed on the new local branch
`m5-authoring` (see Branching below). Nothing is pushed or merged. DECISIONS.md is untouched.

## Commits

| Item | Commit | Summary |
|---|---|---|
| 1 | `6e589cc` | `parts/ti/esd441-dpy.yaml` with cited ratings, TI DPY footprint, Puffin symbol library. |
| 2-4 | `890a66d` | Template: D_VBUS is the ESD441; `vbus_protection` (esd441, tvs0500); CC ESD note. |
| Off-grid | `02547ab` | `off-grid` is now a lint error and blocks write-back. |
| Stored layouts | `df9b891` | The writer places a template from its `layout.kicad_sch` as one rigid block. |

The run report and `docs/previews/usb-c-sink-esd441.png` are in the commit after `df9b891`.

## Test results

- **Full suite:** 612 passed, 2 skipped (the same two zoom-tooltip skips as before). That
  includes every kicad-cli test.
- **Checks:** ruff check, ruff format and mypy are clean. No frontend file changed.
- **New tests:**
  - ESD441 pads against KiCad's footprint;
  - ESD441 ratings and their citations, and no rating finding on a 5.5 V rail;
  - characteristics in a pin rating need citations;
  - both `vbus_protection` options;
  - pending citations scoped to the chosen options;
  - the Puffin library warning clears once the library is listed;
  - stored layouts: rigid placement, wrong symbol, unknown label, a label on a power net, and
    through the service;
  - the split-net guard.

## 1. ESD441 part file

- **Pins and ratings:** from SLVSH26C Rev. C. The extract is in
  `templates/puffin/usb-c-sink-usb2/docs/ti-esd441.md`. Pins are IO (1) and GND (2). Each
  rating carries its own section and page:

  | Rating | Value | Where in the datasheet |
  |---|---|---|
  | VRWM (stand-off) | 5.5 V | §5.6, p. 6 |
  | VBR (breakdown) | 6 V min | §5.6, p. 6 |
  | Clamping, DPY | 8.6 V typ at 6 A, 8/20 µs | §5.6, p. 6 |
  | IPP | 6 A | §5.1, p. 4 |
  | PPP | 45 W | §5.1, p. 4 |
  | IEC 61000-4-2 | ±30 kV contact and air | §5.3, p. 4 |
  | Capacitance | 1 pF typ | §5.6, p. 6 |
  | Leakage | 50 nA max at 5.5 V | §5.6, p. 6 |

  Pin ratings now accept these characteristics; each one needs an entry in `cites`.
- **One datasheet detail to know:** Rev. C lists VRWM 5.5 V in the MAX column. Its revision
  history says the "5.5 V VRWM min limit" was removed. I read 5.5 V as the maximum working
  voltage, which is TI's usual meaning, and used it as the stand-off.
- **Footprint: stock KiCad, matches.** `Package_SON:Texas_DPY0002A_0.6x1mm_P0.65mm` is TI's
  DPY0002A by name.
  - Its pads are 0.3 × 0.5 mm at ±0.35 mm, the same as TI's example land pattern (0.7 mm
    centres), and a test reads them.
  - The only difference: KiCad's corner radius is 0.075 mm, TI's is 0.05 mm.
  - `Diode_SMD:D_SOD-882` is also DFN1006, but its pads are 0.4 × 0.7 mm, so it doesn't match.
- **Symbol: none in stock, so I created a project-local one.**
  - KiCad 9.0.0 has no ESD441 symbol, and no generic unidirectional TVS with IO/GND pins.
  - The nearest, `Power_Protection:TPD1E05U06DPY`, is a different TI part; `Device:D_TVS` is
    bidirectional.
  - I added `Puffin:TVS_Unidirectional_IO_GND` in `parts/symbols/Puffin.kicad_sym`: drawn like
    `Device:D`, with bent cathode-bar ends, pin 1 IO (cathode) and pin 2 GND.
  - Puffin finds the library after the project, global and stock tables, and embeds the symbol
    into the schematic like any other.
- **Consequence:** KiCad's ERC now reports one new warning, `lib_symbol_issues` for D1. It
  appears because the project's sym-lib-table doesn't list the `Puffin` library. A test shows
  the warning clears once `parts/symbols/Puffin.kicad_sym` is added there as `Puffin`. See Q-A.

## 2. Template: D_VBUS is the ESD441

- **Part:** ESD441DPYR on the DPY footprint, IO on VBUS and GND on GND.
- **Citations:** TI SLVAF82B §7.2 (VBUS working voltage ≥ 5 V), Table 7-1 (ESD441 for CC and
  VBUS) and Figure 7-2 (close to the connector), plus the datasheet and the footprint check.
  The extract is in `docs/ti-usb-esd.md`.
- **Rating rule:** passes with no finding. The stand-off of 5.5 V is not below vSafe5V max
  (5.5 V), and breakdown is 6 V minimum. Only U4's existing `rating-margin` remains.
- **Removed:** the old `vbus_tvs_vrwm` parameter and D_VBUS's `vrwm` constraint. They only
  applied to the generic TVS.
- **Part not chosen:** D1 is no longer flagged.
- **Preview:** `docs/previews/usb-c-sink-esd441.png`.

## 3. `vbus_protection` parameter

- **Options:** `esd441` (the default) and `tvs0500`.
  - `tvs0500` places D_VBUS_SURGE, `parts/ti/tvs0500-drv.yaml`: IN on VBUS, GND on GND, KiCad's
    stock `Power_Protection:TVS0500DRV` symbol.
  - Its citation is TI Table 8-1. The option text and the citation note both say the table
    sits in the USB-PD surge section (§8), not in the Type-C ESD recommendations (§7).
- **Not read: the TVS0500 datasheet.** Its citation `tvs0500-ds` is TODO(verify). The part
  file has pins only, taken from KiCad's symbol, with no ratings and no footprint.
- **How the default stays usable:** pending citations used to block the whole template, so
  `tvs0500-ds` would have blocked the default too. They now block only the options that use
  them, so choosing `tvs0500` is refused until the datasheet is read. `puffin template
  verify` still needs every citation filled. See Q-B.

## 4. CC ESD note

Added to the template's notes, citing SLVAF82B §7.2, Table 7-1 and Figure 7-2:
- TI recommends the ESD441 on CC.
- It's left out here because CC1 and CC2 only reach the receptacle and the Rd resistors to
  ground, with no IC on the CC lines.
- CC protection comes back if a CC controller is added.

## Follow-ups

- **Branching (my interpretation; there was no earlier note defining it).**
  - All M5 work had been committed on `m4-ui`, on top of the pushed M4 commits. Each earlier
    milestone had its own branch.
  - I created `m5-authoring` at the tip and did this run's last two commits there.
  - `m4-ui` still points at `890a66d`: it holds the first 24 M5 commits, unpushed, ahead of
    `origin/m4-ui`. I didn't move or reset it. See Q-C.
- **Off-grid as an error (RUN_REPORT question 3).** `off-grid` now blocks write-back like an
  overlap. The USB-C block still lints clean. Text-on-wire and wire-through-pin stay warnings,
  because you named only off-grid.
- **Stored layouts.** Implemented per M5_AUTHORING §c; the as-built notes are in
  M5_AUTHORING.md.
  - **How the author draws it:** in KiCad. Each component's Reference is its local name
    (`R_CC1`), labels carry template net names, and power symbols carry port names.
  - **How Puffin places it:** as one rigid block, moved by a 2.54 mm-aligned offset.
    - Refs become the allocated ones, and labels become the bound or instance nets.
    - A label on a net drawn with power symbols becomes that power symbol.
    - Field positions are kept, and uuids are deterministic.
    - Lint, kicad-cli verification and ERC run as usual.
  - **Tests:** a hand-drawn layout of the test template, with wires, a junction and power
    symbols.
  - **The USB-C template still has no layout.** You'll draw it; until then it auto-places.
  - **Found and fixed while building it:**
    - Verification compared pads by net name with the leading "/" dropped. A net KiCad split
      into "/X" and "X" would have passed, so verification now refuses that. (KiCad 9 does join
      a root-sheet label with a same-name power net; I checked, so the writer doesn't produce
      such a split today.)
    - The block's "Added by Puffin" note could round down into the block. It now sits above it.

## Open questions for Eli

- **Q-A, Puffin symbol library:** how should KiCad find `Puffin:*` symbols?
  - (a) you add `parts/symbols/Puffin.kicad_sym` to the project's sym-lib-table yourself;
  - (b) the writer adds the entry when it places a Puffin symbol, which is a second file it
    would touch;
  - (c) copy the symbol into a library inside the KiCad project.

  Until one of these, ERC shows `lib_symbol_issues` for D1.
- **Q-B, TVS0500 datasheet:** should I download it so the surge option can be completed? I'd
  get `tvs0500.pdf` from ti.com (the URL in KiCad's symbol). I'll state the file size before
  downloading.
- **Q-C, branches:** should `m4-ui` go back to `origin/m4-ui`? The M5 commits are all on
  `m5-authoring`, so nothing would be lost.
- **Q-D, layout and verification:** should `layout.kicad_sch` count toward `content_sha256`?
  As designed in §b it doesn't, so a verified template's layout can change without
  unverifying the template.
- **Q-E, footprint corners:** is KiCad's 0.075 mm corner radius on the DPY pads acceptable,
  against TI's 0.05 mm?
- **Still open from run 1:** Q2 (DNP and `part-unchosen`), Q4 (lint thresholds), Q5
  (placement), Q6 (U4's labels) and Q7 (the stray `usb-preview.*` files). Q1 is settled by the
  ESD441 and its symbol; Q3 by `off-grid` becoming an error.
