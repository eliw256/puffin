---
id: BRD-2026-11-29-roadmap
title: Puffin long-horizon roadmap
author: Claude (reviewer), for Eli
date: 2026-11-29
status: draft for Eli's review (a plan, not a contract)
---

# Puffin roadmap: from the wedge to a full application

A guide, not a schedule. It orders the work so each milestone removes a step Eli would
otherwise do by hand, and so the next milestone has something real to stand on. Effort is in
builder runs (one focused run, overnight or a working session) and is rough.

## Where we are (2026-11-29)

| Milestone | State |
|---|---|
| M0 Core graph | Done |
| M1 Firmware generation (ESP-IDF headers) | Done |
| M2 KiCad import | Done |
| M3 MCP server | Done |
| Write-back (pin moves) | Done |
| M4 Web UI | Done (PR #6 open) |
| M5 Schematic authoring | Steps 0-5 done, stored layouts done, first template (USB-C sink) verified by Eli. Remaining: MCP tools, UI, acceptance run |
| Protocol | v0.2; Library stages 1-2 done; interim gate = GitHub PR approval (settings in progress) |

## Ordering principles

1. **The robot board is the acceptance test.** Each milestone is done when it removes a manual
   step on Eli's real dual-ESP32-S3 robot mainboard, not only on the fixture.
2. **Tool before scale.** A capability is built and proven on one case (one template, one part,
   one board) before it's generalized.
3. **The protocol grows where the work hurts.** Protocol stages land when the current workflow
   needs them, not ahead of time.
4. **Abstract on the second use.** The protocol becomes its own engine once a second application
   uses it. The dev platform is that second application (see Track P).
5. **Out of scope stays out until decided:** PCB layout and routing, BOM sourcing and pricing,
   circuit simulation. Each needs an explicit DECISIONS entry to come in.

## Phase 1: Close the wedge

### M5 Schematic authoring (finish) — 3-5 runs
- MCP tools for templates and authoring; the UI "Add block" flow; the acceptance run.
- **Acceptance:** place the verified USB-C template on U1 from the UI, with write-back; review
  (components, nets, BOM, citations, schematic diff, rendered preview); apply; `check` clean; a
  real KiCad import in sync; `gen` adds the USB assignment; undo and restore both return to the
  start. Plan: docs/M5_PLAN.md.

### M5.5 Project start and housekeeping — 1-2 runs
- `puffin init`: scaffold `puffin.yaml`, folders (hw, fw, parts, templates, library), a KiCad
  project with the Puffin symbol library registered, and a first board.
- Per-run PRs as the norm; PR #6 merged.
- **Acceptance:** Eli starts a new, empty project with one command and reaches a first block
  diagram in the UI without editing YAML by hand.

## Phase 2: Real parts, real board

### M6 Parts pipeline — 3-4 runs
- A documented procedure, then an MCP tool: datasheet PDF → extract (paraphrased, cited) → part
  file with pins, functions, flags and ratings → Eli's review → `puffin part verify` (same model
  as templates: content hash, verified status, CLI-only verification).
- On-demand extraction for KiCad library parts via their `Datasheet` links. No bulk ingestion.
- Replace `example/spi-imu` with the real IMU on Eli's robot.
- **Acceptance:** a part Eli has never added before goes from PDF to verified part file in one
  session, with every pin and rating cited by page.

### M7 Template library: starter set — 3-5 runs
- Templates Eli verifies one by one: 3.3 V LDO with capacitors; ESP32-S3 minimal support (EN RC,
  boot button, decoupling); I²C pull-ups; per-pin decoupling; the robot's motor driver and
  connectors.
- Template authoring UX: start a template from a datasheet's application circuit, draft the
  layout, review in the UI.
- Rating settings: explicit safety factors and derating (PROTOCOL.md §13), e.g. capacitor DC-bias
  derating, voltage margins.
- **Acceptance:** the robot mainboard's support circuitry is built from verified templates.

### Dogfood checkpoint: the robot mainboard in Puffin
- Eli designs (or migrates) the real robot mainboard through Puffin: block diagram, parts,
  templates, KiCad sync, generated headers for both MCUs.
- Everything that hurts during this becomes the input for the next phases. Expect the plan to
  change here.

## Phase 3: Firmware

### M8 Firmware workflow — 3-4 runs
- **Usages:** click a pin, see every line of firmware using its define; open it in Eli's editor.
- **Breakage detection:** `check` flags a pin change that removes or renames a define the firmware
  still uses, before the build fails.
- **Build and flash:** `idf.py build`/`flash` from Puffin, errors mapped to pins where possible;
  a serial monitor view.
- **Acceptance:** move a pin on the robot board; Puffin shows the affected code, regenerates,
  builds and flashes, with no terminal.

### M9 Firmware design view — 2-4 runs
- The same geometry as hardware: block level first. Tasks, queues and shared peripherals as a
  diagram; who accesses a shared resource; timing diagrams from the design (BRD-2026-11-28).
- Agents draft task skeletons and tests; deterministic code generates the wiring.
- **Acceptance:** the robot's inter-MCU UART protocol and IMU task are described in Puffin and
  their skeletons generated.

## Phase 4: Hardware in the loop

### M10 HIL — 3-5 runs (needs a real board and a sigrok-compatible logic analyzer)
- Serial telemetry component (structured JSON lines) and `puffin hil listen`.
- Logic-analyzer capture of named nets, protocol decode, comparison against part timing and
  project constraints.
- Agents write test firmware that reports results; HIL observations become Library evidence
  (`TST-` items).
- **Acceptance:** an SPI transaction on the robot board is captured and checked against the IMU's
  datasheet timing; a deliberately wrong SPI mode is caught.

## Phase 5: Breadth and depth (pick by pain, not in order)

- **Validation:** driver conflict (TX to TX), SPI master/slave roles, more rating checks.
- **Write-back:** 90° and mirrored symbols; net labels and symbol/pin changes (DECISIONS 11.4);
  `writeback: auto` after the evidence threshold; per-user auto-confirm.
- **Schematics:** hierarchical sheets (root-sheet-only today); multi-sheet incoming areas.
- **Generation:** per-board independence (an error on one board doesn't block others); a second
  firmware target (Zephyr devicetree or Arduino, DECISIONS 11.3).
- **UI:** swap action on the pin map; who-edits-what made visible; firmware views.

## Phase 6: Ship it

- **Desktop app:** Tauri shell around the web UI (DECISIONS 11.1).
- **Onboarding:** user docs, a tutorial project, a two-minute demo of the round trip.
- **Sharing:** template and part libraries other engineers can use (verified status travels with
  the content hash; a template verified by someone else is shown as such, never as yours).
- **Release:** license review of third-party content, open-source release, a second engineer
  using it on a real board.

## Track P: the protocol and the dev platform (in parallel)

| Stage | When | Why then |
|---|---|---|
| Gate settings (bot identity, ruleset, CODEOWNERS) | Now | The interim gate isn't real until the builder isn't Eli |
| Dev platform v0 = channel + persistent proposals + decisions inbox (stages 3-4) | During Phase 1 | Relaying and file-overwrite problems already hurt |
| Protocol engine extraction | When the dev platform and Puffin both use the kernel | Second use (PROTOCOL.md §15) |
| Gate spike, then passkey gate (stages 5-6) | Before anyone else contributes, at the latest before Phase 6 | Interim approvals don't scale to other people |
| Alerts (stage 7) | When Eli works away from the desk regularly | Approving from the phone |

## Risks

- **Scope gravity.** Each phase invites more features. Mitigation: the robot board decides
  what's next; Phase 5 is pick-by-pain.
- **Verification fatigue.** Every part and template needs Eli's review. Mitigation: concise,
  well-cited proposals; review in the UI, not in YAML; don't verify what isn't needed yet.
- **The gate on the same machine.** Agents running as Eli's macOS user can reach his
  credentials. Mitigation: no personal GitHub credentials on that user, or a separate user for
  agents.
- **KiCad format drift.** Write-back depends on KiCad 9's file format. Mitigation: kicad-cli
  verification on every write already refuses anything it can't prove.
- **Public repository.** Everything committed is public. Mitigation: paraphrased extracts only,
  no vendor PDFs, no secrets; decide public vs private deliberately.

## Milestone numbering

The spec currently numbers HIL as M6. This roadmap renumbers it to M10, with M6-M9 as above. If
Eli accepts the roadmap, PUFFIN_SPEC.md §6 and DECISIONS need a matching update.
