---
id: BRD-2026-11-29-m5-plan
title: M5 plan, from here to the acceptance run
author: Claude (reviewer), for Eli
date: 2026-11-29
status: proposed; actionable only once Eli approves it (PROTOCOL.md §8)
---

# M5 plan: finishing schematic authoring

Read with docs/M5_AUTHORING.md (the design note) and docs/ROADMAP.md (Phase 1). Steps 0-5 of
the design note are done, stored layouts are done, and the USB-C template is verified by Eli.
This plan covers what's left: step 6 (MCP), step 7 (UI) and step 8 (the acceptance run).

Ground rules for every run in this plan:
- One branch and one PR per run, from `main` once PR #6 is merged (otherwise from
  `m5-authoring`). The run report is the PR description. Builder opens PRs, never approves or
  merges.
- The verified USB-C template must stay verified: no edits to `templates/puffin/usb-c-sink-usb2/`
  unless Eli asks. A run that needs a change there stops and asks.
- Evidence standards (PROTOCOL.md §10): full test suite, kicad-cli verification for anything that
  writes a schematic, screenshots for UI changes.

## Run A: MCP tools (design note step 6)

1. Tools, per M5_AUTHORING.md §e:
   - `list_templates(query?, status?)`: id, title, version, review status (verified by whom and
     when, or unverified), ports, parameters.
   - `get_template(id)`: the full definition, citations with Library IDs, and the stored layout's
     rendered PNG.
   - `propose_template(template, board, instance, bindings, params, writeback)`: one proposal
     through the existing pipeline, returning components, nets, BOM lines, citations, warnings,
     the schematic diff, lint findings and render references.
   - `propose_edit` gains `add_component` (value, params, footprint, dnp), `place` and
     `add_instance`, with `rationale` and `cites` required on agent additions
     (`unverified-addition` warning).
   - `render_schematic(proposal_id?, region?)`: SVG and PNG.
   - `lint_layout(proposal_id?)`.
   - `list_parts(kind?)` and `get_part` with parameters and ratings.
2. Contract update (spec §8 and the MCP server instructions): templates first; cite Library IDs;
   never verify templates or parts; never confirm or restore write-back; unverified additions
   must be justified and cited.
3. Tests through the in-memory MCP client: propose_template on the frozen fixture produces the
   same YAML and schematic bytes as the CLI path; an illegal binding (DP to a pin without
   `usb_serial_jtag.dp`) is refused naming the port and rule; no verify/confirm/restore tool
   exists.
4. **Stop** with the run report.

## Run B: UI prototype of the Add-block flow, then STOP for Eli

The M4 pattern: the look is reviewed before it's wired.
1. A static prototype using the frozen fixture and a real `propose_template` result snapshot:
   - the template picker (search, status badge with reviewer and date, ports, parameters);
   - the binding form (each port's picker filtered by its rule: DP only offers pins with
     `usb_serial_jtag.dp`; existing nets; "new net"; parameters with allowed values and
     citations; illegal choices refused inline with the reason);
   - the review panel tabs: Components, Nets, BOM, Citations, Schematic diff, Preview (the
     rendered PNG with lint findings outlined), the `template-unverified` and
     `unverified-addition` banners, and the existing "Puffin only / Puffin + schematic" choice.
2. Uses the existing palette, dithering rules and components; no new visual language.
3. **Stop** and give Eli the command to open it. His review is the visual spec.

## Run C: UI wired (design note step 7), after Eli approves Run B

1. Wire the approved prototype to the service: picker, binding form, review tabs, apply.
2. Block diagram: an instance shows as a group, passives folded into it, with a toggle to show
   them; the "Add block…" entry on each board.
3. Import review: the "adopt passives" checkbox if it isn't in the UI yet.
4. Playwright e2e: place the template with write-back, review every tab, apply, see the block
   group; an illegal binding is refused; a stale proposal after a concurrent edit is handled.
5. **Stop** with the run report and screenshots.

## Run D: acceptance (design note step 8)

On a scratch copy of the example project (never the frozen fixture):
1. `list_templates` shows `puffin/usb-c-sink-usb2` as verified, with Eli's name and date.
2. From the block diagram: Add block → USB-C sink; bind DP/DM to U1, VBUS to a new `VBUS` net, GND
   to `GND`, VDD to `+3V3`; choose "Puffin + schematic".
3. The review shows every component, net, BOM line and citation, the schematic diff and preview,
   no lint errors, and no `template-unverified` banner (the template is verified).
4. Apply. Then: kicad-cli verification passed; `puffin check` shows only `writeback-unconfirmed`;
   a real `puffin import kicad --dry-run` is in sync; `puffin gen` adds the USB assignment to U1's
   header.
5. Undo, and separately `writeback restore`, each return everything to the start.
6. The same flow through MCP (`propose_template` then `apply_edit`) gives identical results.
7. Record the run as a `TST-` Library item with the commands, outputs and screenshots.
8. **Stop.** Eli then does the manual acceptance himself: the same flow in the UI, opening the
   result in KiCad, and `puffin writeback confirm`.

## Closing M5 (after Eli's acceptance)

- M5_AUTHORING.md gets a final as-built section; BACKLOG updated (items done, items deferred).
- DECISIONS entries for anything decided along the way, written only on Eli's approval.
- ROADMAP "Where we are" updated.

## Likely decisions for Eli along the way

- Run B: the look of the binding form and review tabs.
- Whether the instance group in the block diagram can be expanded/collapsed or is always folded.
- Whether agents may place templates that are unverified at all, or only propose them for review.
