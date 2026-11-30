# M5: schematic authoring, design note

Status: **approved 2026-11-26** with the resolutions at the end, which override the body where
they differ. Implementation proceeds per Steps; stop after step 3 for template review.

**Goal:** Puffin authors schematic content instead of only syncing it. It adds components
(passives included), nets and labels to the graph and writes them into the KiCad schematic. It
also instantiates reviewed subcircuits (templates) as one proposal. KiCad stays the authority
for connectivity, and `kicad-cli` verifies every write. Puffin never moves hand-placed items
unless asked. PCB layout stays out of scope (spec §2.7, §3, §5.3; DECISIONS "Schematic
authoring").

Facts below come from the frozen fixture (`tests/fixtures/dual-esp32s3-robot`, KiCad 9.0.0
format) and the installed kicad-cli 9.0.0:
- The fixture has 4 `Device:C`, 3 `Device:R`, 1 `Switch:SW_Push`, 3 `power:+3V3`, 3 `power:GND`
  and 2 `power:PWR_FLAG`. All of them are unmanaged today.
- It has 13 local labels, no global labels and 50 wires. Paper size is A4.
- 24 of 27 symbols have an empty `Footprint` field. Passive values are `10k`, `100 nF` and `1 µF`.
- kicad-cli 9 provides `sch export netlist`, `sch export svg` and `sch erc`.
- The stock libraries ship `Connector:USB_C_Receptacle_USB2.0_16P`,
  `Power_Protection:USBLC6-2SC6` and `Device:R`/`C`.

---

## a. Passives as managed parts

### Generic part definitions

New bundled parts under `parts/generic/`:

| Part id | Pins | Parameters (`*` = required) |
|---|---|---|
| `generic/resistor` | `1`, `2` | `value*` (Ω), `tolerance`, `power` (W), `voltage` (V) |
| `generic/capacitor` | `1`, `2` | `value*` (F), `voltage*` (V), `dielectric` (C0G, X5R, X7R…), `tolerance` |
| `generic/capacitor-polarized` | `+`, `-` | as capacitor |
| `generic/diode` | `A`, `K` | `kind*` (signal, schottky, zener, tvs), `vr` (V), `if` (A), `vbr`/`vc` for TVS |
| `generic/connector-N` | `1`…`N` | `pitch`, `rating_a` |

These are **generic** because their behaviour comes entirely from the parameters. A part with its
own pinout and datasheet (an ESD array such as USBLC6-2SC6, or a USB-C receptacle) gets a normal
datasheet-backed part file with cited pins, exactly like the ESP32-S3.

A part definition gains a `parameters` block: name, unit, required, allowed values, and a
`symbol` hint (`Device:R`) used when Puffin places it.

### Components

A component gains three optional fields:

```yaml
components:
  R7:
    part: generic/resistor
    board: main
    value: 5.1k                    # parsed with SI prefixes and the part's unit
    params: {tolerance: 1%, power: 0.063}
    footprint: Resistor_SMD:R_0402_1005Metric
```

### Validation

New rules, each with a passing and a failing test:
- `param-missing`: a required parameter is absent.
- `param-invalid`: a value doesn't parse or isn't an allowed choice.
- `rating`: a capacitor's `voltage` is below the net's rail voltage. This only works for nets
  whose rail names a voltage (`3v3`, `5v`). See **Q1**: it relaxes "rails are plain strings,
  no arithmetic". Rails that don't parse give no rating check, not a guess.
- `footprint-missing`: a warning, never an error. 24 of 27 fixture symbols have no footprint.

### In the graph

Passives are ordinary components with ordinary endpoints (`R7.1`, `R7.2`).
- A series resistor now joins two real nets instead of leaving an unmanaged hole. That replaces
  the M2 "series passive split" warning for managed passives, and removes the backlog item
  "series passives as pass-through" for them.
- The block diagram hides passives by default (a toggle shows them) and groups them under the
  component they serve when a template says so (e.g. "decoupling for U1.3V3").

### Import

- A symbol becomes managed by a `Puffin_Part` field, as today.
- New: **adoption.** The change set lists unmanaged symbols whose library id maps to a generic
  part (`Device:R` → `generic/resistor`, `Device:C` → `generic/capacitor`, `Device:D*`,
  `Connector_Generic:Conn_01xNN`). `puffin import kicad --adopt-passives` (and a checkbox in
  the UI import review) adds them as components:
  - `value` comes from the symbol's `Value` field;
  - `footprint` comes from its `Footprint` field;
  - write-back adds the `Puffin_Part` field to those symbols (that field and nothing else).

  Adoption is opt-in so an existing project doesn't suddenly gain 24 components on the next
  import.
- **Unmanaged stays.** Anything not adopted (buttons, test points, mounting holes, logos) is
  excluded and counted, as today. The series-passive warning remains for unmanaged passives.

### Generation

- Firmware generation ignores passives: they have no firmware meaning.
- A BOM view (graph only, no sourcing or pricing, which stay out of scope) lists
  `part, value, params, footprint, refs`. The review panel uses it (§f).

## b. Templates (subcircuits)

### Location and format

`templates/<namespace>/<name>/` in the project. Bundled templates ship the same way as bundled
parts (`puffin/_bundled_templates`), and the project's own copy wins.

```
templates/puffin/usb-c-sink-usb2/
  template.yaml      # the definition below
  layout.kicad_sch   # the stored layout: a small schematic drawn in KiCad by the author
  docs/              # extracted, citable text of the sources (like parts/*/docs)
```

### `template.yaml` (shape; field names refined in implementation)

```yaml
id: puffin/usb-c-sink-usb2
version: 1
title: USB-C sink, USB 2.0 data
summary: USB-C receptacle as a sink with Rd on CC1/CC2, ESD on D+/D-/VBUS, VBUS out.
review:                       # set only by the engineer (puffin template verify)
  status: unverified          # verified | unverified
  version: null               # template version that was verified
  reviewer: null
  date: null
  content_sha256: null        # hash of everything except `review`; mismatch => unverified
  notes: ""

citations:
  typec-rd:   {document: "USB Type-C Cable and Connector Spec R2.x", location: "TODO(verify)"}
  esp-usb:    {document: "ESP32-S3 Hardware Design Guidelines", location: "TODO(verify)"}
  usblc6-pin: {document: "USBLC6-2 datasheet (ST)", location: "TODO(verify)"}

parameters:
  rd:    {type: resistance, default: 5.1k, allowed: [5.1k], cite: [typec-rd]}
  rd_tolerance: {type: percent, default: TODO(verify), cite: [typec-rd]}  # tolerance from the spec text
  series_r: {type: resistance, default: 0, cite: [esp-usb]}      # see g: may be dropped

ports:                        # how the block meets the rest of the design
  VBUS: {kind: power, direction: out, rail: 5v, description: "VBUS from the receptacle"}
  GND:  {kind: ground}
  DP:   {kind: signal, requires: {function: usb_serial_jtag.dp}}
  DM:   {kind: signal, requires: {function: usb_serial_jtag.dm}}

components:                   # local refs; real refdes allocated at instantiation
  J:    {part: generic-or-specific/usb-c-receptacle-usb2-16p, cite: [typec-rd]}
  R_CC1: {part: generic/resistor, value: "{rd}", params: {tolerance: "{rd_tolerance}"}, cite: [typec-rd]}
  R_CC2: {part: generic/resistor, value: "{rd}", params: {tolerance: "{rd_tolerance}"}, cite: [typec-rd]}
  U_ESD: {part: st/usblc6-2sc6, cite: [usblc6-pin, esp-usb]}

nets:                         # internal connectivity; port names bind outward
  VBUS: [J.VBUS, U_ESD.VBUS]
  GND:  [J.GND, R_CC1.2, R_CC2.2, U_ESD.GND]   # shield: a parameter with cited options (resolution 8)
  CC1:  [J.CC1, R_CC1.1]
  CC2:  [J.CC2, R_CC2.1]
  DP:   [J.DP, U_ESD.IO1]     # J.D+ A6/B6 both
  DM:   [J.DM, U_ESD.IO2]

assignments:                  # applied to the MCU that DP/DM bind to
  usb_serial_jtag: {dp: DP, dm: DM}

rules:                        # checked at instantiation, on top of normal validation
  - port: DP
    must_bind: mcu_pin        # DP/DM must reach an MCU pin directly
  - ports: [DP, DM]
    same_component: true
  - port: VBUS
    rail_matches: 5v
```

Every component value and every parameter default carries `cite`. A template with an uncited
value fails to load.

### Status and integrity

- `review.content_sha256` covers everything except `review` itself, the layout file and the docs.
  Any edit makes the template **unverified** automatically. A hand-edited `status: verified`
  doesn't survive.
- `puffin template verify <id> --reviewer NAME` is the only way to set it, and it is CLI only.
  MCP gets no tool for it, the same rule as write-back confirm.

### Instantiation: one proposal

`propose_template(template, board, instance, bindings, params, writeback)` expands into a normal
op batch and goes through the existing propose → review → apply pipeline. Undo works through
recorded inverse ops, as today.
1. **Parameters:** defaults, overridden by `params`, checked against `allowed` and types.
2. **Refdes allocation:** the next free number per prefix (R, C, D, J, U…). This counts refs in
   the graph **and** every ref in the board's schematic, managed or not, so a new R4 can never
   collide with an unmanaged R4. The allocation is deterministic: lowest free numbers, in the
   template's component order.
3. **Port binding:** each port binds to an existing net or an endpoint, or creates a new net
   named `<INSTANCE>_<PORT>`. For example, `DP → U1.GPIO20` joins `U1.GPIO20` to the new net
   `USB_DP`. Rules are checked here, and failures are errors naming the port and the rule.
4. **Internal nets** get `<INSTANCE>_<NET>` names (`USB_CC1`).
5. **Ops:**
   - `add_component` (with value, params and footprint) for each component;
   - `connect` for each net;
   - `assign_pin` for template assignments;
   - one new op, `add_instance`, which records:

```yaml
instances:
  USB:
    template: puffin/usb-c-sink-usb2
    version: 1
    content_sha256: …
    review: unverified        # snapshot at instantiation
    params: {rd: 5.1k}
    bindings: {VBUS: VBUS, GND: GND, DP: U1.GPIO20, DM: U1.GPIO19}
    components: {J: J1, R_CC1: R4, R_CC2: R5, U_ESD: U4}
```

The instance record lets the UI group the block, lets `check` warn when the template later
changes (`template-changed`), and lets the review show what came from where.

**Unverified is always flagged.** A proposal from an unverified template carries a
`template-unverified` warning that can't be suppressed or overridden. The review panel shows
it as a banner, and `apply` still works. A verified template whose content hash no longer
matches is treated as unverified.

## c. Schematic authoring

This extends write-back with a second, separate writer for **additions only**. The pin-move
writer is unchanged.

### What may be written

- **New symbols:**
  - instances placed fresh, with refdes, `Value`, `Footprint`, `Puffin_Part` and
    `Puffin_Board` fields;
  - the library definition is copied into `lib_symbols` if it isn't already there, resolved
    through the project `sym-lib-table`, then the KiCad global libraries, and refused if
    missing.
- **Labels-only connectivity:**
  - every new symbol pin that's on a net gets a short stub plus a local label with the net
    name;
  - power nets get a power symbol, using the same `lib_id` the schematic already uses for
    that net (`power:+3V3`, `power:GND`), or a stock one;
  - unconnected template pins get a `no_connect`;
  - no wires are drawn between new symbols and existing ones.
- **Joining existing nets** works only by label name. That's safe for labelled nets and power
  nets.
  - An existing **unlabelled** net (`Net-(…)`, e.g. the EN RC nodes) is refused, with the hint
    "name the net in KiCad first". Adding a label onto an existing wire would touch
    hand-placed geometry.
- **Template blocks** keep their stored layout from `layout.kicad_sch`:
  - symbols, internal wires, labels and no-connects are translated as a unit;
  - refs are rewritten to the allocated ones, and port labels renamed to the bound net names;
  - uuids are `uuid5(schematic hash, instance, local item)`, so the same proposal gives the same
    bytes.
- **Never:** editing, moving or deleting any existing item, or changing paper size or the
  title block. Asking for a specific change to an existing item (Q4) is a separate, explicit op.

### The incoming area

- New items go in a region to the right of the bounding box of existing content, on the page
  if it fits.
- Each proposal stacks its blocks top to bottom there, on the 1.27 mm grid, with a text note
  "Added by Puffin, <date>, proposal <id>". The engineer moves things into place in KiCad
  afterwards.
- If the page is full, the block goes past the page border, and the review says so with a
  layout warning. Puffin doesn't resize the page unasked.

### Verification

Verification is the same closed loop as write-back, at propose time:
- the modified schematic goes to a temp dir with copies of `sym-lib-table` and project libs;
- kicad-cli exports the netlist;
- the result must equal the original's connectivity plus exactly the expected new parts and
  connections, over **all** parts, managed or not;
- `build_changes(graph after, netlist)` must come back empty;
- `kicad-cli sch erc` runs before and after, and new ERC violations on new items show up as
  warnings in the review. Pre-existing violations are ignored.

### Safety

These rules are unchanged from write-back:
- lock-file refusal at propose and at apply;
- hashes checked at apply;
- all-or-nothing apply with rollback;
- the checkpoint and stacking model;
- `writeback-unconfirmed` until `puffin writeback confirm`, and restore undoes the lot;
- root sheet only;
- no MCP tool for confirm or restore.

## d. Layout quality

### Geometric lint

Lint is deterministic and runs on new items against everything on the sheet:
- symbol body or field text overlapping another symbol, label or text;
- label or field text crossing a wire;
- a wire passing through a pin endpoint it doesn't end at (kicad-cli catches the connection;
  lint catches the look);
- a wire or label end off the 1.27 mm grid, or a symbol origin off-grid;
- dangling stubs, and labels not on a wire end.

Text extents use KiCad's stroke font metrics (glyph advance per character times size). They're
tested against kicad-cli's SVG output on the fixture, the same way the UI's selection box was
tested against the browser. Overlap on new items is an **error** that blocks write-back; the
other checks are warnings.

### Convention rules

These are warnings, each with a reason:
- power symbols point up and ground symbols point down;
- inputs sit on the left of a block and outputs on the right, using pin types and template port
  directions;
- each decoupling capacitor sits within a set distance of the pin it decouples (templates declare
  `near: <port or pin>`);
- labels read left to right.

### Rendered preview

- `kicad-cli sch export svg` of the modified temp schematic, cropped to the incoming area, plus a
  whole-sheet thumbnail.
- The SVG is returned by `render_schematic` for the AI and shown in the review panel for the
  human.
- PNG rasterizing is optional and only needed if a model can't read SVG (Q5).

### AI layout

- `place` ops reposition **only items created in the current pending checkpoint**. The writer
  refuses any uuid that existed at the checkpoint.
- Every `place` reruns lint and verification. AI layout can make a new block tidier, never
  rearrange the engineer's drawing.

## e. The AI's role

- **Templates:** choose a template, fill parameters and bindings, explain the choice, and cite
  (template citations come along automatically).
- **Non-template additions:** a `propose_edit` adding components or nets without a template
  needs a `rationale` and `cites` on each added component.
  - It's flagged `unverified-addition` in review, can't be suppressed, and stays visible next
    to unverified templates.
- **Status:** the AI never verifies a template, never edits a template's `review`, and never
  confirms a write-back.

### New MCP tools

| Tool | Purpose |
|---|---|
| `list_templates(query?, status?)` | id, title, version, status, ports, parameters |
| `get_template(id)` | full definition, citations, the layout preview SVG |
| `propose_template(template, board, instance, bindings, params, writeback)` | one proposal, as in b |
| `propose_edit` | gains ops `add_component` (value/params/footprint), `place`, `add_instance`; `rationale`/`cites` on additions |
| `render_schematic(proposal_id?, region?)` | SVG of the current or proposed schematic |
| `lint_layout(proposal_id?)` | geometric and convention findings |
| `list_parts(kind?)` / `get_part` | generic and specific parts, with parameters |

The behaviour contract (spec §8) gains the rules already added there.

## f. UI

- **Block diagram:** each board container gets "Add block…". It opens a template picker with
  search, a status badge (verified with reviewer and date, or **unverified**), and the ports and
  parameters.
- **Binding form:**
  - each port gets a picker of existing nets, or MCU pins filtered by the port's rule (DP shows
    only pins with `usb_serial_jtag.dp`), or "new net";
  - parameters show their allowed values and citations;
  - illegal bindings are refused inline with the rule's reason.
- **Review panel:** tabs, filled from the proposal:
  - **Components:** refdes, part, value, footprint, source (template local ref or
    "AI addition");
  - **Nets:** added nets and joined nets;
  - **BOM lines** added;
  - **Citations:** each value with its document and location;
  - **Schematic diff:** the text diff;
  - **Preview:** the rendered SVG crop, with lint findings drawn as outlines.

  Banners for `template-unverified` and `unverified-addition` sit at the top and can't be
  dismissed. The existing "Puffin only" / "Puffin + schematic" choice applies.
- The block diagram then shows the instance as a group, with passives folded into it.

## g. First template: USB-C sink with USB 2.0 data (acceptance test)

`puffin/usb-c-sink-usb2`, instantiated on the example's U1, from the UI, as one proposal.

### Contents

- **Receptacle:** `Connector:USB_C_Receptacle_USB2.0_16P` (stock symbol). It needs a part file
  citing the receptacle pinout:
  - A6/B6 D+, A7/B7 D−, A5 CC1, B5 CC2;
  - A4/B4/A9/B9 VBUS, A1/B1/A12/B12 GND, SHIELD.

  Q2: cite the Type-C spec's pin assignment, or a specific receptacle's datasheet?
- **CC1, CC2:** one Rd pull-down each to GND, so a source sees a sink and supplies default
  USB power. Cite the Type-C specification's sink Rd requirement. The value expected is 5.1 kΩ,
  **to be confirmed from the spec text**, along with its tolerance.
- **ESD:** USBLC6-2SC6 (`Power_Protection:USBLC6-2SC6`) on D+, D− and VBUS. It needs a new
  datasheet-backed part file. The placement next to the connector is cited from Espressif's
  ESP32-S3 Hardware Design Guidelines, USB section.
- **Data:**
  - D+ → U1.GPIO20 (`usb_serial_jtag.dp`) and D− → U1.GPIO19 (`usb_serial_jtag.dm`). Pin data
    is already cited from the module datasheet, Table 3-1.
  - The `usb` flag is exempt for `usb_serial_jtag`, so no override is needed.
  - Any series resistors or reserved capacitors are included **only if** the Espressif guidelines
    call for them. Their values come from that text, or they're dropped (Q3).
- **VBUS:** to the bound power net (`rail: 5v`). The example has no 5 V net today, so the
  acceptance binds VBUS to a new net `VBUS`. Regulation to 3V3 is out of this template.
- **Assignments:** `usb_serial_jtag.dp/dm` on U1, applied in the same proposal.

### Citations

Every value and connection above gets a `docs/` extract and a location. No location in this
note is filled in from memory: each stays `TODO(verify)` until it's read from the document.
Until then, the template can't load as cited, so it can't pass (rule b).

### Acceptance

1. `list_templates` shows the template as **unverified**.
2. From the block diagram:
   - Add block → USB-C sink;
   - bind DP/DM to U1, VBUS to the new net `VBUS`, GND to `GND`;
   - choose "Puffin + schematic".
3. The review shows:
   - J1, two resistors, the ESD part;
   - the nets and BOM lines;
   - citations for every value;
   - the schematic diff and SVG preview;
   - layout lint with no errors;
   - the `template-unverified` banner.
4. Apply, then check:
   - kicad-cli verification passed;
   - `puffin check` shows only `writeback-unconfirmed`;
   - a real `puffin import kicad --dry-run` is in sync;
   - `puffin gen` adds the USB assignment to the header.
5. You review the template and run `puffin template verify`. It counts as verified only then.
6. Undo and `writeback restore` both return everything to the start.

---

## Steps (after approval)

0. Spec and DECISIONS updated (done with this note).
1. Generic parts, the `parameters` block, the component fields `value`/`params`/`footprint`,
   validation rules and BOM view. The `add_component` op gains the fields. Golden round-trip
   tests.
2. Import adoption (`--adopt-passives`, UI checkbox), with `Puffin_Part` written to adopted
   symbols through write-back.
3. Template format, loader, content hash, `puffin template verify`, instantiation into one op
   batch, `add_instance`, and the `template-unverified` warning. No schematic writing yet.
4. Additions writer:
   - lib_symbols copy, the incoming area, labels and power symbols;
   - template layout translation and deterministic uuids;
   - kicad-cli verification, plus the ERC before/after diff.
5. Layout lint (geometric and convention) and the SVG render.
6. MCP tools and the contract update.
7. UI: Add block, the binding form, the review tabs, and instance groups in the block diagram.
8. Parts and docs for the receptacle and USBLC6-2SC6, the USB-C template and its citations, then
   the acceptance run. Then your review.

## Tests (planned)

- Every new validation rule passes and fails.
- Generic part parsing (SI prefixes, units).
- Refdes allocation counts unmanaged schematic refs.
- Instantiation is deterministic: same inputs, byte-identical YAML and schematic.
- Rule failures name the port.
- An uncited value refuses to load. A changed template becomes unverified.
- The writer never changes bytes of existing items: a byte-range test like write-back's.
- A forced verification mismatch writes nothing. The lock file refuses.
- Joining an unlabelled net is refused.
- Lint: each geometric rule against a hand-made fixture copy. Text metrics checked against
  kicad-cli SVG.
- E2E: the acceptance run in the browser with kicad-cli (skipped without it, and counted).

## Questions for you

1. **Rail voltages for rating checks.** Allow parsing rails of the form `NvN` and `Nv` into
   volts, only for rating checks? Supply-conflict stays plain-string comparison.
2. **Receptacle pinout source.** The USB Type-C spec's pin assignment table, or a specific
   receptacle's datasheet (which also fixes the footprint)?
3. **USB data-line extras.** Include series resistors or capacitor footprints on D+/D− only if
   the Espressif guidelines call for them, with their values? Otherwise drop them.
4. **Explicit edits to existing items.** Leave "move/edit an existing schematic item on request"
   out of M5 (my proposal), or include a narrow op for it now?
5. **Preview for the AI.** Is SVG enough, or should `render_schematic` also return a PNG? That
   would add a rasterizer dependency.
6. **Adoption default.** Keep `--adopt-passives` opt-in for existing projects, and make it the
   default for projects created after M5?

## Resolutions (review, 2026-11-26)

1. **Rail voltages are declared, never parsed from names.** A project `rails:` section gives each
   rail `nominal_v` and `max_v`, and may list nets explicitly (`nets: [VBUS]`) for nets with no
   power pin carrying the rail. Template ports declare the same fields. Instantiating a template
   whose port rail is not in the project adds it with a `set_rail` op, cited. The `rating` rule
   compares a capacitor's `voltage` with the highest `max_v` among the rails of the nets on its
   pins. Rails with no declared voltage get no rating check. `supply-conflict` stays a
   plain-string comparison.
2. **Receptacle pinout:** cite a specific, real receptacle's datasheet (Eli chooses from two or
   three common 16-pin USB 2.0 receptacles). The Type-C specification is the secondary source
   for signal meanings. Check that the stock `USB_C_Receptacle_USB2.0_16P` symbol's pin numbers
   match the chosen part's footprint pads.
3. **D+/D- extras** only as Espressif's guidelines describe, with their values. "Reserve" means
   DNP: a `dnp: true` component field, written to KiCad's DNP attribute.
4. **Edits to existing schematic items:** out of M5.
5. **`render_schematic` returns SVG and PNG.** The PNG is what a model inspects. A rasterizer
   becomes a dependency.
6. **Adoption:** a project setting `settings.adopt_passives`. Absent means false (existing
   projects); projects created by Puffin after M5 get `true`.
7. **Correction: adoption edits existing symbols.** Writing `Puffin_Part` onto adopted symbols
   is the **one sanctioned exception** to "never touch hand-placed items": the field is
   written hidden (no visual change), each symbol is listed in the review, the result is verified
   by kicad-cli (connectivity unchanged, the field present), and it is recorded in DECISIONS.
8. **Corrections to the template sketch:** Rd's tolerance is TODO(verify) like every other value;
   the shield connection becomes a template parameter whose options each need a citation; the
   USBLC6-2SC6 connections, its VBUS pin included, follow ST's datasheet application circuit,
   cited.

## As built: steps 1 to 3 (2026-11-26)

- **Generic parts** live in `parts/generic/`: resistor, capacitor, capacitor-polarized, diode,
  tvs-bidirectional. Single-row connectors `generic/connector-1x01` to `1x40` are synthesized by
  the loader. Pin numbers were checked against the installed KiCad 9.0.0 `Device` and
  `Connector_Generic` symbols. A part declares `parameters`, `prefix`, `symbol` and `adopt`
  (the lib_ids it adopts).
- **Capacitor `voltage` is optional,** not required as the sketch had it. Adopted capacitors
  have no voltage in KiCad, and a required parameter would block every import. A missing
  rating on a declared rail is the `rating-unknown` warning instead.
- **Adoption board choice:**
  - the one board of the managed parts on the same signal nets;
  - else the same rule on power nets;
  - else the schematic's only board;
  - otherwise the first board, with `import-adopt-board`.

  On the fixture, C1 and C3 (shared +3V3/GND decoupling) get that warning.
- **The hidden field** is inserted after the symbol's last property, at the symbol's origin,
  in KiCad's own indentation. An existing empty `Puffin_Part` is filled; a different non-empty
  one is refused. kicad-cli checks three things: connectivity is identical, the field is
  present, and the imported graph is in sync. The import and the field write apply as one
  checkpointed transaction (`kind: import+fields`).
- **Templates:**
  - Port binding accepts a net name or `COMPONENT.PIN`. Port rails with voltages become
    `set_rail` ops that list the bound net.
  - `allow_pending` exists only for structural tests. The service never passes it.
  - Unbound required ports, wrong pin functions, the same-component rule, bad parameters,
    clashing names and pending citations are all reported together.
- **USB-C template** (`templates/puffin/usb-c-sink-usb2/`) is in the repo, unverified, with 8
  citations pending (see its header). Read so far:
  - Espressif's guidelines: `docs/espressif-usb.md`;
  - the KiCad stock symbols, for pin numbers.

  Not yet read: the ST USBLC6-2 datasheet (fetch timed out), the Type-C spec (28 MB zip), and
  the receptacle datasheets.
- **Type-C citations filled (2026-11-26)** from the Release 2.5 PDF: Rd (Table 4-28), Rd on
  both CC pins (§4.5.2.2.3.1), the USB 2.0-only pinout (Table 3-5), and the shell (§3.2.1
  note 11). The shield parameter is gone: the spec requires the shell on the PCB ground plane,
  so "open" was never a compliant option. Rd tolerance is a choice between the spec's two
  resistor options (10% or 20%); the default is 10%. Still pending:
  - the vSafe5V range: the Type-C spec defers to USB PD;
  - the ST datasheet: st.com refuses automated downloads;
  - the Espressif RC figure values;
  - the receptacle datasheet.
- **ST citations filled (2026-11-26)** from the USBLC6-2 datasheet, Doc ID 11265 Rev 5
  (October 2011). That copy came from JLCPCB's part page (C7519), because st.com refuses
  automated downloads. Sources used:
  - the pinout: Figure 1, p. 1, which matches the KiCad symbol;
  - the USB 2.0 application circuit: Figure 14, p. 8;
  - short tracks to the I/O, VBUS and GND pins: §2.3, p. 5.

  st.com publishes a newer revision; check these against it during review. Figure 14 also shows
  a VBUS-to-GND capacitor with no value. Still pending:
  - the vSafe5V range (USB PD);
  - the Espressif RC figure values;
  - the receptacle datasheet.
- **All USB-C template citations read (2026-11-27).**
  - **Receptacle:** GCT's USB4105 drawing, revision B. Its pinout, shell-to-GND rule and pad
    layout match the part file and KiCad's footprint.
  - **D+/D- capacitors:** Espressif's Fig. 10 (PDF p. 19) marks C32/C33 NC with no value, so they
    are reserved parts (`dnp: true`) without a value, and the `line_c` parameters are gone.
  - **VBUS range:** USB PD R3.3 Table 4.9 (p. 89) gives vSafe5V as 4.75-5.5 V.
  - **DNP validation:** reserved (DNP) parts no longer need a value (`param-missing` skips them).
    They do need a footprint: `footprint-missing` now warns for them too, since a reserved part
    exists only as its footprint.

## As built: step 4, the additions writer (2026-11-27)

- **Modules:** `puffin/kicad/library.py` (symbol lookup and embedding), `additions.py` (the
  writer) and `render.py` (SVG and PNG). `propose_template(..., writeback=True)` and
  `puffin template add --writeback [--preview FILE.png]` use them. Apply, checkpoint and
  confirm/restore are the write-back ones.
- **Library symbols:**
  - Symbols resolve through the project `sym-lib-table`, then the user's global one, then
    KiCad's stock folder. Derived (`extends`) symbols are flattened, as KiCad does.
  - The embedded `Device:R` is byte-identical to the copy KiCad embedded in the fixture.
  - Symbols already embedded are reused.
- **Placement:**
  - No stored layouts yet. The writer auto-places with a shelf packer.
  - Two-pin passives are rotated horizontal. Every connected pin gets a 2.54 mm stub plus a
    local label, or a power symbol when the net already uses one (GND, +3V3). Unconnected pins
    get no-connect markers.
  - Reference and value sit above each part and its pin labels.
- **Incoming area:**
  - The writer tries the right of the content, then below it (above the title block), then
    below it left of the title block.
  - On the A4 fixture none fits, so the block goes past the page edge with a note. Nothing
    resizes the page. kicad-cli's SVG keeps off-page content, and the preview crops to the
    area.
- **One change at existing items (accepted by Eli, 2026-11-27):** a template port bound to an existing
  free pin (U1.GPIO20) needs a stub and label at that pin, and its no-connect marker removed.
  - It's allowed only when the pin end carries nothing else, the rule write-back uses for its
    target pin.
  - Each one is listed in the edits.
  - Every other change to an existing pin or net is refused.
- **Verification:**
  - Every old pad stays on its net; joined pins move from unconnected to the expected net.
  - Every new pad is on its graph net, and no other pads appear.
  - `build_changes` comes back empty. That check caught 22 vs "22": import now treats a value
    equal as text as unchanged.
  - kicad-cli ERC runs before and after; new violations show up as warnings. For the USB-C
    block: none.
- **Rasterizer:** resvg-py 0.5.0 (MIT wrapper around resvg). It rejects mm-sized SVGs, so the
  PNG step rewrites the size in pixels.
- **Not yet:** template stored layouts (`layout.kicad_sch` translation), layout lint and
  convention rules (step 5), MCP tools (step 6), UI (step 7).

## As built: step 5 and placement (2026-11-27, unattended run)

- **Lint** (`puffin/kicad/lint.py`) judges only new items: those whose uuid is not in the
  original file.
  - Errors, which block write-back: `overlap-symbols`, `overlap-text`, `text-on-body`, and
    `off-grid` (1.27 mm; raised from a warning at Eli's request on 2026-11-27).
  - Warnings: `text-on-wire` (not for a label's text along a wire of its own net: one it is
    attached to, joined at an end or a T, or one carrying the same name; refined 2026-11-28),
    `label-on-crossing` (a label anchored where unconnected wires cross), `wire-through-pin`,
    `power-orientation`,
    `pin-side` (input and output pins only), `decoupling-far` (capacitors on supply rails, more
    than 25.4 mm from another part's pin on that rail).
  - The text model is (0.95 n + 0.45) s by 1.45 s, checked against kicad-cli's SVG ink.
  - Fields follow KiCad's left/right swap when the field angle plus the symbol angle is 180
    or 270 degrees.
- **Placement without a stored layout** goes by signal flow:
  - the connector first, with its pull-downs under it;
  - then protection;
  - then series parts, each chain's MCU-side parts stacked under its series part;
  - rows by the connector's pins.

  Two-pin parts to ground stand vertical with ground below. The USB-C block lints clean.
- **Diode symbols:** zener and Schottky choose their own via the part's `symbol_by`. A TVS stays
  on `Device:D`, because KiCad 9's `Device:D_TVS` is bidirectional (question for Eli in
  docs/RUN_REPORT.md).

## As built: stored layouts and the ESD441 (2026-11-27)

- **Stored layouts** (`puffin/kicad/layout.py`, used by the additions writer when given the
  template library; the service always passes it). A template opts in with
  `layout: layout.kicad_sch`. The author draws that file in KiCad:
  - one symbol per component, with Reference set to the local name (`R_CC1`) and the lib_id
    Puffin places for the part;
  - wires, junctions and no-connects as usual;
  - local labels named after template nets (ports or internal nets);
  - power symbols valued with a port name.

  On placement, the block moves by one offset that is a whole number of 2.54 mm steps.
  - Refs become the allocated ones.
  - Labels become the bound or instance net names. A label on a net that the schematic draws
    with power symbols becomes that power symbol, pointing down for ground and up for supplies.
  - Field positions come from the layout.
  - uuids are `uuid5(schematic hash, layout:<instance>:<layout item uuid>)`.
  - A new block goes below any auto-placed parts in the incoming area.

  Refused:
  - an item off the 1.27 mm grid;
  - a missing symbol, a wrong lib_id, or a unit other than 1;
  - a symbol that names no template component;
  - a global or hierarchical label;
  - a label or power symbol that names no template net with a placed pin.

  Symbols of components left out by `when` are skipped. Their wires stay, so ERC may flag
  them. Lint, kicad-cli verification and ERC run as for any addition.

  Tested with a hand-drawn layout of the test template
  (`tests/fixtures/templates/test/usb-like/layout.kicad_sch`). The USB-C template's layout was
  seeded on 2026-11-28 from the signal-flow placement (see below).
- **Verification** also refuses a net name that KiCad splits into two nets ("/X" and "X").
  Pads are compared by name with the sheet path dropped, so such a split would otherwise pass.
  KiCad 9 joins a root-sheet local label with a power net of the same name (checked), so this is
  a guard, not a case the writer produces.
- **The block note** ("Added by Puffin …") now rounds toward the top of the page, so it sits
  above the block. It used to round down the page, which could put it inside the block (lint
  caught that with the stored layout).
- **TI ESD441** (`parts/ti/esd441-dpy.yaml`):
  - The symbol is `Puffin:TVS_Unidirectional_IO_GND` from Puffin's own library,
    `parts/symbols/Puffin.kicad_sym`. Symbol lookup falls back to it after the project table,
    the global table and the stock folder.
  - KiCad warns `lib_symbol_issues` until that file is in the project's symbol library table as
    `Puffin`; a test shows the warning clears once it is.
  - Pin ratings can carry clamping, surge, IEC, capacitance and leakage figures, each with its
    own datasheet location in `cites`.
- **Pending citations** block instantiation only when the chosen options use them. The USB-C
  template's `tvs0500` option is refused until the TVS0500 datasheet is read. `template
  verify` still needs every citation filled.

## As built: review of run 2 (2026-11-28, docs/REVIEW.md items 1-7)

- **Layout in the hash (item 4).** `content_sha256` now includes the layout file's bytes. This
  supersedes §b, which left the layout out. Editing the drawing therefore unverifies a verified
  template. The `docs/` extracts stay out of the hash.
- **Layout checked on load (item 6a, `puffin/templates/layout_check.py`).** kicad-cli exports
  the layout's netlist. The load fails, naming each difference, unless:
  - its components are exactly the template's local names;
  - every net is a template net or port with the same name and the same pads (all pads of each
    pin), drawn with a label or power symbol;
  - every pin on no template net is unconnected.

  Every component counts, including the alternatives an option chooses between (`when`), so one
  drawing covers every option. When a symbol is skipped for the chosen option, the wires,
  labels, power symbols and markers that reach only its pins are skipped too. Without kicad-cli
  the template still loads, but the writer refuses to use an unchecked layout. Results are
  cached by content hash and path.
- **Power symbols in a layout** become a label when the bound net has no power symbol in the
  target schematic: ground points down, supplies point up.
- **USB-C layout (item 6b).** `templates/puffin/usb-c-sink-usb2/layout.kicad_sch` was seeded
  from the signal-flow placement, plus D_VBUS_SURGE (the TVS0500 option) beside D_VBUS.
  - `layout.kicad_pro` and a `sym-lib-table` beside it let KiCad open it standalone. The table
    lists the Puffin library by a path relative to the repository
    (`${KIPRJMOD}/../../../parts/symbols/Puffin.kicad_sym`).
  - It passes check 6a. Eli tidies it in KiCad.
- **Puffin symbols in KiCad projects (item 1).** When an edit places a `Puffin:` symbol, the
  writer plans two more files in the schematic's folder:
  - `Puffin.kicad_sym`, holding only the symbols used (it is created, or the missing symbols are
    added; existing ones are kept);
  - a `Puffin` entry, `${KIPRJMOD}/Puffin.kicad_sym`, in `sym-lib-table`, created when the table
    is missing.

  An existing Puffin entry pointing elsewhere is left alone and noted. Both files appear in the
  proposal's edits and `extra_files`, are checked for staleness at apply, are written in the
  same transaction and are saved in the checkpoint, so restore undoes them (or deletes a created
  file). ERC runs with them in place, and D1's `lib_symbol_issues` warning is gone.
  - Symbol lookup now skips sym-lib-table entries whose file doesn't exist.

## As built: step 6, MCP tools (2026-11-30, M5 Run A)

Per docs/M5_PLAN.md Run A and §e above.
- **New tools** (all read-only; proposals still apply only through `apply_edit`):
  - `list_templates(query?, status?)`: each entry carries its Library ID (`TPL-…`).
  - `get_template(id)`: adds `citation_ids` (citation key → `SRC-<template>#<key>`) and the
    stored layout, rendered to SVG and PNG under `.puffin/renders/`, with whether check 6a
    passed.
  - `propose_template(…)`: the existing service path. It adds `citation_ids` and, with
    writeback, a render of the incoming area. Its lint findings are in the writeback plan.
  - `render_schematic(proposal_id?, schematic?, region?)`: the current file or a proposal's
    result, cropped to the incoming area by default.
  - `lint_layout(proposal_id?)`: for a proposal, or, with none, the items added since the last
    confirm (the uuids not in the checkpoint copy).
  - `list_parts(kind?)`: `get_part` gains `library_id`; it already returned parameters and
    ratings.
- **Agent additions:** over MCP, every `add_component` needs a `rationale` and `cites`, each of
  which must resolve as a Library ID or a doc section id.
  - Otherwise the call is refused with `addition-uncited`. When it resolves, the component is
    flagged `unverified-addition`, which can't be suppressed.
  - The reason and citations stay in the proposal; the graph doesn't store them.
  - With writeback, new parts go through the additions writer.
  - The engineer's own UI and CLI edits aren't flagged (PROTOCOL.md v0.2 §7).
- **`place` ops** (`puffin/kicad/place.py`) are schematic-only. They're only allowed while a
  write-back is pending, and can't be mixed with graph edits.
  - A part moves with its own wiring: the new wires reachable from its pins, plus the labels,
    junctions, no-connects and power symbols on them (at wire ends or along wires). A whole
    instance moves as one block.
  - Refused:
    - anything that existed at the checkpoint;
    - a part wired to another part (move the instance instead);
    - moves that aren't multiples of 1.27 mm.
  - Every move is linted against the checkpoint copy and verified by kicad-cli: the netlist must
    not change. Applying it stacks on the pending checkpoint, so `writeback restore` undoes it
    too.
- **Contract:** rules 9–13 in the MCP instructions (templates first; cited additions; Library
  IDs; never verify, confirm or restore; show diff, lint and render). PUFFIN_SPEC.md §8 matches.
- **Tests:** `tests/test_mcp_authoring.py`.
  - No tool name contains verify, confirm, restore, approve or sign.
  - The MCP and CLI paths write byte-identical `puffin.yaml` and schematic.
  - An illegal binding is refused, naming the port and the rule.
  - Addition citations are enforced.
  - `place` works for an instance and for a single part, and refuses existing parts, wired parts
    and off-grid moves.
