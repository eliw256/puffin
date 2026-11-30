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

---

# Run 3 report, 2026-11-28: review of run 2 (docs/REVIEW.md)

Scope: items 1-7 of docs/REVIEW.md, which the reviewer recorded as approved by Eli. The file
lists no "Decisions for Eli", so nothing was skipped as unanswered. Commits are on local branch
`m5-authoring`; nothing is pushed or merged. DECISIONS.md is untouched. docs/REVIEW.md is left
untracked, as I found it.

## Commits

| Item | Commit | Summary |
|---|---|---|
| 2 | `5450136` | TVS0500 datasheet read; part ratings cited; `tvs0500-ds` filled. |
| 1, 4, 5, 6 | `30e842e` | Layout hashed and checked on load; USB-C layout seeded; Puffin symbols copied into KiCad projects. |
| - | `d1ef3ff` | A mypy fix in the service (a shadowed variable). |
| 3 | (no commit) | `m4-ui` reset to `origin/m4-ui`. |

The report is in the commit after `d1ef3ff`.

## Test results

- **Full suite:** 615 passed, 2 skipped. The two skips are the same pre-existing zoom-tooltip
  checks. All kicad-cli tests ran.
- **Checks:** ruff check, ruff format and mypy are clean. No frontend file changed.
- **New or changed tests:**
  - the layout must match the template to load (a misnamed label, a cut wire, a renamed
    symbol);
  - the layout counts toward the hash, and docs/ doesn't;
  - pending citations are scoped to options (moved onto the test template);
  - the tvs0500 option instantiates and reports `rating-margin`;
  - the writer plans `Puffin.kicad_sym` and the sym-lib-table entry, with no ERC warning left;
  - the Puffin library already present is reused;
  - end to end, apply writes both files and restore undoes both.

## Item by item

1. **Puffin symbol library (Q-A). Done.** When an edit places a `Puffin:` symbol, the writer
   also plans two changes in the KiCad project folder (`hw/robot/` in the fixture):
   - `Puffin.kicad_sym`, holding only the symbols used: created if absent, with missing symbols
     added and existing ones kept;
   - a `Puffin` entry, `${KIPRJMOD}/Puffin.kicad_sym`, added to `sym-lib-table`. The table is
     created if absent, and other entries are kept.

   How the two files are handled:
   - Both appear in the proposal's edits, in its `extra_files`, and in the "applying also
     writes …" warning.
   - Apply refuses if either changed since the proposal. Both are written in the write-back
     transaction and saved in the checkpoint; restore puts back the table and deletes the
     created library.
   - A test checks that nothing points into `parts/symbols/`.
   - ERC runs with both files in place, and D1's `lib_symbol_issues` warning is gone.
   - If a project already lists a `Puffin` library at another path, the writer leaves it alone
     and says so.
   - Side change: symbol lookup now ignores sym-lib-table entries whose file doesn't exist.
2. **TVS0500 (Q-B). Done.** You approved the download in chat (tvs0500.pdf, ti.com,
   1,352,964 bytes); it is gitignored. The extract is in `docs/ti-tvs0500.md`, and the part file
   and the `tvs0500-ds` citation are filled from it:

   | Rating | Value | Where in the datasheet |
   |---|---|---|
   | Pins | IN on 4, 5, 6; GND on 1, 2, 3 and the pad | §6, p. 4 |
   | Stand-off | 5 V | §7.4, p. 5 |
   | Breakdown | 7.5 V min | §7.6, p. 6 |
   | Clamping | 9.2 V typ (9.5 V max) at 43 A, 8/20 µs | §7.6, p. 6 |
   | IPP, PPP | 43 A, 400 W | §7.1, p. 5 |
   | IEC 61000-4-2 | ±24 kV contact, ±30 kV air | §7.3, p. 5 |
   | Capacitance | 155 pF | §7.6, p. 6 |
   | Leakage | 5.5 nA max at 5 V | §7.6, p. 6 |

   The template now has no pending citation, and the tvs0500 option instantiates.
   - **Finding, voltage:** the stand-off is 5 V, below vSafe5V max (5.5 V). Because breakdown is
     7.5 V minimum, Puffin reports `rating-margin`, not an error. The datasheet is stricter than
     that margin, though: §10 says to keep the input within 0 to 5 V.
   - **Finding, slew rate:** §8.5.3 recommends input slew below 2.5 V/µs (0.7 V/µs at 125 °C).
     Faster edges make it clamp for a few µs, which is harmless, but frequent fast edges can
     overheat it. A hot-plugged VBUS can rise faster than that.
   - Both findings are in the template's citation note, the option text and D_VBUS_SURGE's role.
   - **No footprint, deliberately.** KiCad 9 has no `Texas_DRV0006A`. The nearest,
     `WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm`, has the same 1.0 × 1.6 mm pad and 0.65 mm pitch, but
     different signal pads: 0.375 × 0.4 mm at ±0.8875 mm, against TI's 0.45 × 0.3 mm at
     ±0.975 mm (p. 20). The `footprint-missing` rule only covers generic parts, so nothing
     flags this automatically.
3. **Branch reset (Q-C). Done.** Before resetting, I confirmed that `origin/m4-ui..m4-ui` was 24
   commits, `m5-authoring..m4-ui` was 0, and `m4-ui` (`890a66d`) was an ancestor of
   `m5-authoring`. So every commit on `m4-ui` beyond `origin/m4-ui` was on `m5-authoring`. Then
   `git branch -f m4-ui origin/m4-ui`; `m4-ui` is now at `0f6f8bc`, level with origin.
4. **Layout in the hash (Q-D). Done.** `content_sha256` includes the layout file's bytes, and
   `docs/` stays out. Adding the layout to the USB-C template changed its hash; it was
   unverified anyway.
5. **DPY corner radius (Q-E). Recorded** as accepted in the part file, the template citation
   and the extract.
6. **Stored layouts.**
   - **a. Check on load. Done.** The loader exports the layout's netlist with kicad-cli. The
     load fails, naming each difference, unless:
     - the components are exactly the template's local names;
     - every net is a template net or port with the same name and pads;
     - every pin that should be free is unconnected.

     All option alternatives must be drawn, so one drawing covers every option. When placing,
     the writer skips an unchosen alternative's symbol together with the wiring only it uses.

     Without kicad-cli the template still loads, but the writer refuses an unchecked layout.
     Results are cached, so the check doesn't rerun on every load.
   - **b. Seeded. Done.** `templates/puffin/usb-c-sink-usb2/layout.kicad_sch` comes from the
     current signal-flow placement, plus D_VBUS_SURGE (TVS0500) beside D_VBUS.
     - It follows the conventions: references are local names (J, R_CC1, U_ESD …), labels are
       template nets (CC1, DP_CONN, DP …), and port power symbols are GND and VDD.
     - It passes 6a. The template now names it, and the service places the USB-C block from it.
     - Small related change: a layout power symbol whose bound net has no power symbol in the
       target schematic is drawn as a label.
   - **c. How to open and edit it in KiCad, standalone:**
     1. In KiCad 9, choose File → Open Project and open
        `templates/puffin/usb-c-sink-usb2/layout.kicad_pro` (full path:
        `/Users/blu/Documents/claude_experiments/puffin/puffin/templates/puffin/usb-c-sink-usb2/layout.kicad_pro`).
        The `sym-lib-table` beside it lists the `Puffin` library by a path inside this
        repository, `${KIPRJMOD}/../../../parts/symbols/Puffin.kicad_sym`. The stock libraries
        come from your global table.
     2. Open `layout.kicad_sch` from the project window.
     3. Tidy freely: move symbols and fields, and draw wires instead of label pairs where you
        like. Keep every reference as the template's local name, and don't annotate (KiCad's
        annotation would rename them). Keep a label or power symbol on every net, named after
        the template net or port. Draw both D_VBUS and D_VBUS_SURGE.
     4. Keep items on the 1.27 mm grid, keep every symbol at unit 1, and use local labels only.
     5. Save, then run
        `uv run puffin template show puffin/usb-c-sink-usb2 --path examples/dual-esp32s3-robot`
        from the repository root (any project works; `--path` is required). Loading the
        template runs check 6a and names any difference; on a mismatch the command fails.
     6. Saving changes the template's hash. After review, run `puffin template verify` as usual.

     An ERC run on the layout by itself shows only "power pin not driven", normal for a
     fragment: no library-link issues.
7. **Run-1 questions.** Nothing needed changing.
   - Q2: DNP parts already weren't flagged by `part-unchosen`, and a test covers it.
   - Q4, Q5, Q6: unchanged, as accepted.
   - Q7: `usb-preview.*` left alone.

## Open questions for Eli

- **TVS0500 on VBUS.** Its 5 V input limit (§10) and 2.5 V/µs slew recommendation (§8.5.3) both
  sit awkwardly with VBUS: vSafe5V reaches 5.5 V, and hot-plug edges can be fast. Keep it as the
  surge option, change it, or drop it?
- **TVS0500 footprint.** Should I make a project-local footprint from TI's DRV0006A land
  pattern, or will you pick one?

---

# Run 4 report, 2026-11-28 (overnight): the protocol work order

Scope: the overnight work order in docs/REVIEW.md, items 1–6. It is marked APPROVED by Eli
(interim), quoting his chat message of 2026-11-28: "Turn it into PROTOCOL.md, I would like to run
this overnight with minimal interference." Documentation and planning only. All commits are on
`m5-authoring`; nothing is pushed or merged. I didn't touch templates, parts or product code,
didn't start implementing the protocol, and didn't act on the "Decisions for Eli". docs/REVIEW.md
is left untracked, as I found it.

## Commits

| Item | Commit | Summary |
|---|---|---|
| 1 | `c7ed8a6` | `PROTOCOL.md` v0.1 committed exactly as provided. |
| 2 | `e65af9f` | Design board BRD-2026-11-28: outline with a front-matter header, plus the image. |
| 3 | `c600f39` | `CLAUDE.md`, agent onboarding (80 lines). |
| 4 | `eafb938` | `docs/PROTOCOL_IMPLEMENTATION.md`, the kernel design note (no code). |
| 5 | `40b59fa` | PUFFIN_SPEC.md §12, user journey and flows. |
| 6 | `270dca4` | BACKLOG: `puffin init`, protocol stages, on-demand datasheet extraction. |

## Tests

No product code changed, so I didn't rerun the suite. The last full run was at `98ce2b2`, the
previous commit with code changes: 616 passed, 2 skipped. To check the spec's move-a-pin branches
against real behaviour, I ran the service on a scratch copy of the fixture (results under item 5).

## Item by item

1. **PROTOCOL.md:** committed unchanged. Proposed changes are under "Proposed protocol changes"
   below, not in the file (§9.6).
2. **Board:** the outline gets YAML front matter: `id: BRD-2026-11-28`, title, author Eli, date
   2026-11-28, the image file, and a note that the outline flattens the image's cross-links
   ("(see above)") and the image is authoritative for which cards connect. The board text is
   unchanged.
3. **CLAUDE.md:** covers the reading order (as PROTOCOL.md §12, plus the milestone notes), the
   channel conventions (what counts as actionable), run discipline, trust walls, evidence
   standards and how to run the checks (pytest, ruff, mypy, plus kicad-cli and Playwright and what
   happens without them). It points to PROTOCOL.md rather than copying it.
4. **Design note:** sections a–e as asked, plus a table of what exists today. Main points:
   - **Library:** items stay where they are; derived IDs map existing artifacts without
     rewriting them (for example `SRC-puffin/usb-c-sink-usb2#pd-vsafe5v` for a template
     citation, `DEC-11.4`, `RUN-…`, `REV-…`); keyword (BM25) search through CLI and MCP.
   - **Channel:** one Markdown file per message (avoids the merge conflicts M3 found with
     append-only files); REVIEW.md and RUN_REPORT.md become generated views; alerting by inbox at
     start, GitHub mirroring, or scheduled runs.
   - **Proposals:** persistent records with the §7 states. Today's mapping: the `p_` hash ids,
     `.puffin/history.jsonl`, the write-back checkpoint, and the `stale-proposal` error.
   - **Gate:** four options (local page, a separate static page, GitHub PR approval, signed
     commit), a threat model per option, key pinning and the interim mechanism. The WebAuthn
     specifics come from general knowledge and are marked *(unverified)*; a spike is the stage
     before the gate.
   - **Stages:** seven, with effort in builder runs and what each replaces.
   - **Decisions for Eli:** D1–D6, each with options and a recommendation.
5. **Spec §12:** the journey, move-a-pin, add-a-peripheral and the proposal states, citing
   BRD-2026-11-28, with the reviewer's corrections marked. I checked the move-a-pin branches
   against the code instead of describing them from the board alone:
   - **Can't carry this signal:** refused on drop, with free legal pins suggested.
   - **In use:** proposed but refused with `pin-double-assigned` and `pin-net-conflict`; there is
     no proposal id to apply.
   - **Needs override:** refused with `flagged-pin` until an override is recorded.
   - **Swap:** works as one batch through the core or MCP (`tests/test_batch.py`), but the UI has
     no swap action. Two plain `move_pin` ops don't swap: the second moves both assignments.
   - **"Puffin only":** ends in the `graph-drift` warning, after the `kicad-overwrite` warning at
     propose time.
   - **Connected** (target already on another net): the board doesn't cover it, so the spec says
     validation decides, without inventing more.

   It's §12, not inserted earlier, so existing references to §11 (DECISIONS.md) stay valid. The
   WIP flows are listed as open.
6. **BACKLOG:** a new Project section (`puffin init`), a new Protocol section (the seven stages,
   blocked on D1–D6), and on-demand datasheet extraction under Parts.

## Proposed protocol changes (for Eli's approval, §9.6)

1. **Who records an interim approval.** §8's rules say agents never create approval records, but
   the interim mechanism has the reviewer, an agent, record the approval in REVIEW.md.
   *Proposal:* call the reviewer's entry a quotation, not an approval record, or have Eli add
   interim approvals himself (or use GitHub PR approvals, which §8 already allows).
2. **Overlapping authority in the truth map (§4).** `puffin.yaml` is authoritative for nets, and
   `.kicad_sch` for connectivity, and each lists the other as its source.
   *Proposal:* say that connectivity is shared and reconciled. Import brings KiCad's changes in,
   verified write-back sends Puffin's out, `.puffin/state.json` records the last point they
   agreed, and drift warnings flag either side changing.
3. **Which proposals need a signature (§7).** As written, every proposal passes through Approved
   with a signature. Under Principle 2, the engineer's own UI edits would then need a passkey tap
   per drag. *Proposal:* add a scope rule (design note D5; recommendation: gate agent-authored
   proposals, verification, write-back confirm/restore, DECISIONS entries and protocol changes).
4. **"Latest" review and report (§12).** REVIEW.md puts the newest section at the top, RUN_REPORT.md
   at the bottom. *Proposal:* pick one order, or say "newest section" explicitly. It goes away
   once the channel exists.
5. **IDs with slashes (§5).** `TPL-` and `PRT-` use the existing ids, which contain `/`
   (`TPL-puffin/usb-c-sink-usb2`). That's fine for search, but those IDs can't be file names.
   *Proposal:* note that `TPL-`/`PRT-` IDs are references, not file names.

## The "Decisions for Eli" in REVIEW.md are out of date

- **1. TVS0500 as the VBUS surge option:** answered in chat on 2026-11-28 ("Let's drop TVS0500 and
  its footprint then"). It was carried out in `98ce2b2` (option, part, citations, extract and test
  removed).
- **2. TVS0500 footprint:** moot.
- **3. The USB-C template layout:** Eli tidied it in KiCad, and with his approved cleanup it's in
  `98ce2b2`: it matches the template, places with kicad-cli verification, and has no lint errors.
  What's left is Eli's: review the template's citations and run `puffin template verify`.

The reviewer may want to update that section.

## Open questions for Eli

- **The design note's D1–D6:** ID format, where Library and channel files live, the signing
  option, key pinning, which steps need a signature, and which proposals to persist. Each has a
  recommendation in `docs/PROTOCOL_IMPLEMENTATION.md`.
- **The proposed protocol changes 1–5 above.**

---

# Run 5 report, 2026-11-29: push, PR, and the run-4 review

Scope, from Eli in chat: push and open a PR; then read CLAUDE.md and the newest section of
docs/REVIEW.md ("Review of run 4", at the bottom); act on its approved instructions; append this
report; stop.

## Push and PR

- I pushed `m5-authoring` to origin as a new branch and opened
  [eliw256/puffin#6](https://github.com/eliw256/puffin/pull/6) into `main`. It's open and
  mergeable, and the repository has no CI checks configured.
- `m4-ui` (M4, 19 commits) was pushed earlier but never had its own PR. `m5-authoring` builds on
  it, so PR #6 carries M4 and M5 together, as its description says.
- Commits since run 4, all in the PR:
  - `523460d`: `puffin template list/show/verify` work outside a project, on the bundled
    templates. Before this, `template verify` failed from the repository root asking for
    puffin.yaml.
  - `1d67a5b`: Eli's layout edit, moving R_CC2 and its CC2 wiring 3.81 mm left.
  - `7cbb8f6`: **the USB-C template, verified by Eli** on 2026-11-29 with `puffin template
    verify` (content `1edfbe57…`, notes "Verified sources and layout"). Two tests now check
    that it's verified.
- The full suite passed before pushing: 617 passed, 2 skipped (the same two pre-existing skips).
  ruff and mypy are clean.
- This report is a new local commit after the push and is not on the PR yet.

## The run-4 review: nothing approved, so nothing done

- The section's own header says everything in it is proposed and not actionable until Eli
  approves it.
- None of the four instructions has an approval: no "Approved" under any of them, and no quoted
  approval from Eli. Every "Decisions for Eli" answer is blank. Eli's chat message asked me to act
  on *approved* instructions, which isn't an approval of these.
- So I didn't commit docs/REVIEW.md, didn't change PROTOCOL.md, didn't start the Library, didn't
  write docs/GITHUB_GATE.md, and changed no GitHub settings.

Still open, as written in the review:

| Item | What it asks | Waiting on |
|---|---|---|
| Instruction 1 | Commit docs/REVIEW.md (it is still untracked, so its history isn't recorded) | approval |
| Instruction 2 | PROTOCOL.md v0.2 with run 4's changes 1–5, using the reviewer's choices, plus a changelog line | approval; the "Protocol changes 1–5" decision |
| Instruction 3 | Library stages 1–2 (index, search, show, new; MCP tools; derived IDs) | approval; D1 and D2 |
| Instruction 4 | docs/GITHUB_GATE.md for the PR-approval gate (G3), changing no settings | approval; D3 |
| D1–D6 | ID format, location, signing, key pinning, signature scope, which proposals to persist | Eli's answers |

Notes for the reviewer and Eli:
- **D1:** the reviewer's caveat holds. Numbers allocated per prefix would collide on parallel
  branches, for example two runs both taking PRP-0008. Date-and-slug IDs avoid that without a
  central allocator.
- **D3:** the plan question is real. I didn't check GitHub's current rules for branch protection
  on private repositories; that can be looked up when D3 is decided.
- **The USB-C template reminder is resolved.** Eli reviewed the template and ran `puffin template
  verify` (`7cbb8f6`).
- **The layout polish now has a cost.** The suggestions are: remove the CC/D± crossings by moving
  R4 and R5, move the connector-side labels, and put C7 and D1 below the rail with ground
  pointing down. The template is verified now, so any edit to `layout.kicad_sch` makes it
  unverified until Eli verifies it again.
- **CLAUDE.md is out of date on ordering.** It says REVIEW.md has its newest section at the top.
  The reviewer has switched to newest at the bottom (the ordering note in "Review of run 4"),
  which is proposed protocol change 4. I left CLAUDE.md alone: updating it belongs with that
  change, which isn't approved yet.

## Open questions for Eli

- Approve or decline proposed instructions 1–4, and answer D1–D6 and the protocol-changes item, in
  docs/REVIEW.md.
- Push this report so PR #6 includes it?

---

# Run 6 report, 2026-11-29: the approved run-4 instructions

Scope, from Eli in chat: read CLAUDE.md and the newest REVIEW.md section ("Review of run 4", at
the bottom); act on its approved instructions; append this report; stop.

That section now has an "Instructions" status line: interim approval, quoting Eli's chat message
of 2026-11-29, "Approve all recommendations. date-slug OK for D1." It covers instructions 1–4 and
every recommendation under "Decisions for Eli", and each decision has an answer. I did
instructions 1–4.

Commits are on `m5-authoring`, local and not pushed; the scope didn't say to push. PR #6 doesn't
have them yet. I changed no GitHub settings.

## Commits

| Item | Commit | Summary |
|---|---|---|
| 1 | `d1de67f` | docs/REVIEW.md committed exactly as the reviewer wrote it. |
| 2 | `6f92079` | PROTOCOL.md v0.2: run 4's changes 1–5, plus a changelog. |
| 4 | `cfbb500` | docs/GITHUB_GATE.md: the interim PR-approval gate (G3). |
| 3 | `98ce956` | Library stages 1–2: `puffin library index/search/show/new`, MCP `library_search`/`library_get`. |
| docs | `9e8ac5c` | CLAUDE.md, the design note and BACKLOG updated to match. |

## Tests

- **Full suite:** 625 passed, 2 skipped, the same two pre-existing skips. That's up from 617,
  with new tests for the Library and the MCP tools.
- **Checks:** ruff check, ruff format and mypy are clean.

## Item by item

1. **REVIEW.md** is committed unchanged.
2. **PROTOCOL.md v0.2:**
   - **§8:** the interim gate is a GitHub PR approval from Eli's account. A reviewer's quotation is
     not an approval record: it authorizes a run's written scope, and never a gated step.
   - **§4:** connectivity is shared between `puffin.yaml` and the schematic. Import and verified
     write-back reconcile them, and `state.json` records where they last agreed.
   - **§7:** the signature scope is D5 (c).
   - **§6 and §12:** the newest section goes at the bottom of both channel files.
   - **§5:** `TPL-`/`PRT-` IDs are references, not file names.
   - **One judgment call:** under v0.2's own rules, protocol changes are gated and a quotation
     can't approve a gated step. So the changelog says v0.2 takes effect when Eli approves the PR
     that carries it, rather than calling it already approved. Eli may want that differently.
3. **The Library** (`puffin/evidence`), with D1's `PREFIX-YYYY-MM-DD-slug` IDs and D2's
   `library/` at the root.
   - **The index** is rebuilt from the files on every call, so it can't go stale. On this
     repository it holds 59 items: BRD 1, DEC 9, PRT 11, REV 3, RUN 5, SRC 29, TPL 1.
   - **Derived IDs** map existing artifacts without rewriting them. For example:
     - `TPL-puffin/usb-c-sink-usb2`;
     - `SRC-puffin/usb-c-sink-usb2#pd-vsafe5v` for a citation, marked read or TODO(verify);
     - `SRC-puffin/usb-c-sink-usb2/ti-esd441` for an extract;
     - `PRT-ti/esd441-dpy`;
     - `DEC-11.4` and `DEC-m1-header-format`;
     - `RUN-2026-11-27-run-2-report-evening` and `REV-2026-11-29-…`.

     Files with front matter carry their own ID (`BRD-2026-11-28`). Duplicate IDs are refused.
   - **Search:** an exact ID first, then BM25 over title and body, with snippets, and no new
     dependency. "USB-C VBUS diode" ranks the USB-C template and its TI and ESD sources first.
   - **New items:** `puffin library new SRC|TST|BRD` writes `library/<folder>/<ID>.md` with
     front matter; source extracts start as TODO(verify). Decisions, reviews and run reports
     aren't created here, because they have their homes (and DECISIONS.md is Eli's).
   - **CLI and MCP:** `puffin library index|search|show|new` needs no project. `index --write`
     writes the derived `library/index.jsonl`, which is gitignored. The MCP tools are
     `library_search` and `library_get`, with new error codes `invalid-argument` and
     `invalid-library`.
   - No channel or gate work, as instructed.
4. **docs/GITHUB_GATE.md** covers: what a gated PR looks like; the builder's limits (opens it,
   never approves, merges, dismisses reviews or changes settings); what Eli does; the settings
   only Eli makes; and the limits of G3. It states the D3 plan check as Eli's.

## Findings

- **The gate needs a separate builder identity.** This session's `gh` and `git push` run as Eli's
  own account (eliw256). I checked that read-only with `gh api user`, and PR #6 was opened that
  way. An agent holding Eli's token could approve or merge as Eli, so G3 isn't a gate until the
  builder uses its own account or a limited token. GITHUB_GATE.md puts this first among Eli's
  settings.
- **The repository is public** (checked read-only, 2026-11-29). The private-repository plan
  caveat in D3 may not apply; GITHUB_GATE.md asks Eli to confirm the rules take effect.
- **CLAUDE.md said the newest REVIEW.md section is at the top;** it now says bottom, matching
  v0.2.

## Open questions for Eli

- **Push these commits to PR #6?** Approving that PR is also how v0.2 takes effect, under its own
  §8.
- **The GitHub settings in docs/GITHUB_GATE.md** are yours to make: a builder identity, branch
  protection or a ruleset, CODEOWNERS, and the `gated` label.
- **The v0.2 changelog wording:** is "takes effect when Eli approves the PR" right, or do you
  consider your quoted message enough for this version?

---

# Run 7 report, 2026-11-30: the dev platform work order

Scope, from Eli in chat: read CLAUDE.md and the newest REVIEW.md section ("Review of the dev
platform design note, and the next work order", 2026-11-30); do its work order in order, one PR
per item where it changes code or gated documents; append the reports here; stop after the
Burrow prototype.

The work order is approved: interim, quoting Eli on 2026-11-29, "Approve all. I like the name
Burrow." It covers P1–P8, the roadmap, the M5 plan and items 1–5. I did items 1–5 and stopped.
I merged nothing and changed no GitHub settings. Eli merged PRs #7 and #8 during the run
(2026-11-30, 04:32 and 04:33 UTC); #9 and #10 are open.

## PRs

| Item | PR | Branch | Gated? |
|---|---|---|---|
| 1–2 | [eliw256/puffin#7](https://github.com/eliw256/puffin/pull/7) (merged) | `dev-platform` | No: documentation only |
| 3 | [eliw256/puffin#8](https://github.com/eliw256/puffin/pull/8) (merged) | `gated-roadmap-burrow` | **Yes**: spec §6, DECISIONS, PROTOCOL.md v0.3 |
| 4 | [eliw256/puffin#9](https://github.com/eliw256/puffin/pull/9) | `m5-run-a` | **Yes, in part**: spec §8 |
| 5 | [eliw256/puffin#10](https://github.com/eliw256/puffin/pull/10) | `burrow-prototype` | No |

All four PRs branch from `main` (PR #6 is merged) and touch separate files, so they can be
merged in any order. This report lives only in the item-5 PR, to avoid conflicting appends.

## Item by item

1. **Reviewer documents:** REVIEW.md, ROADMAP.md, M5_PLAN.md and DEV_PLATFORM_BRIEF.md are
   committed unchanged, in PR #7.
2. **Decisions and amendments in docs/DEV_PLATFORM.md** (PR #7). P1 is Burrow, and P2–P8 are
   each option (a). The five amendments are each marked **[amendment N]**:
   1. No PR can reach Approved while PRs are authored by the engineer's account, and the UI says
      so plainly.
   2. The sample builder-identity recommendation is now "a separate machine account".
   3. Git provenance sits next to each record's `from:`, with a mismatch flag.
   4. The CLI works on the reviewer's Linux VM: no server, no token, no macOS-only dependencies,
      tested on Linux.
   5. The migration refuses an uncommitted REVIEW.md or RUN_REPORT.md.
3. **Gated documents** (PR #8):
   - PUFFIN_SPEC.md §6 renumbered: M6 parts pipeline, M7 template starter set, M8 firmware
     workflow, M9 firmware design view, M10 HIL.
   - Two DECISIONS.md entries: the roadmap, and Burrow P1–P8.
   - PROTOCOL.md v0.3: `RUN-` names a run, and run reports are messages (P4).
   - **How the DECISIONS entries are worded:** "decided by Eli (quoted), recorded by the
     builder, taking effect when Eli approves this PR". PROTOCOL.md §12 forbids agents from
     writing decision entries attributed to the engineer, so the PR approval is what makes them
     Eli's.
   - The roadmap's M5.5 ("project start and housekeeping") isn't in the spec. The instruction
     named only HIL and M6–M9; it can be added if Eli wants it.
4. **M5 Run A** (PR #9). The full report is that PR's description. In short:
   - Six new read-only MCP tools: templates, renders, lint and parts.
   - Cited agent additions: `rationale` and resolving `cites` are required, and the result is
     flagged `unverified-addition`.
   - `place` ops for items added since the last confirm, linted and kicad-cli verified.
   - Contract rules 9–13, matched in spec §8.
   - The MCP and CLI paths write byte-identical results.
   - Full suite: 634 passed, 2 skipped.
5. **The Burrow prototype** (`burrow/web/prototype/`): static Inbox, Channel and Proposal page.
   - **Look:** Puffin's palette, fonts (Inter and JetBrains Mono, copied with their OFL licence
     texts) and dither rules. Party marks are cool-colour ordered dithers drawn on whole device
     pixels. Orange outlines and glyphs mark "unsigned (interim)" and "approvals impossible".
   - **Data:** this repository's real state: open decisions, PRs #7 and #8, run reports.
   - **Build:** plain HTML, CSS and JS, so **no npm install** and nothing downloaded. The real UI
     is Svelte 5 (P3).
   - **Checked in the browser:** fonts load, every dither mark draws, and the console shows no
     errors. I fixed two layout faults found that way: the filter row wrapping, and the
     proposal board overflowing at narrow widths.

## Open it

From the repository root, on the `burrow-prototype` branch:

```bash
python3 -m http.server 5200 --bind 127.0.0.1 --directory burrow/web/prototype
```

Then visit http://127.0.0.1:5200/: `#inbox` (home), `#channel` and `#proposal`. Your review is
the visual spec.

## Findings

- **Every PR is still authored by eliw256,** so none can be approved on GitHub, only merged. The
  prototype's banner states this, as amendment 1 requires. #8 (gated) was accepted by merging,
  as its description said it would have to be.
- **One stale line in the work order:** "approving PR #6 (which makes PROTOCOL.md v0.2 take
  effect)" is still listed as open, but PR #6 was merged on 2026-11-29 at 14:29 UTC.
- **A bug the lint caught in Run A:** the first `place` version missed labels placed partway
  along a wire, as in Eli's layout. Fixed and tested (details in PR #9).

## Still open, only Eli can do these

- Create the builder's machine account and switch the builder to it.
- Set the branch ruleset and CODEOWNERS on `main`.
- Decide public or private.
- Review the prototype's look.
