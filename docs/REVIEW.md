# Review of run 3, and the overnight work order (reviewer: Claude, chat session), 2026-11-28

How this file works (see PROTOCOL.md §6-§8):
- The reviewer only PROPOSES. An item is actionable only when marked approved by Eli. Interim
  approvals quote Eli's message verbatim with its date.
- Items under "Decisions for Eli" are never actionable until Eli writes his answer under them.
  Skip them and list them as still open.
- When done, append a run report to docs/RUN_REPORT.md and stop. Don't push or merge.

## Review of run 3

Run 3 completed all seven approved items. Highlights: the stored layout is checked against the
template on load, the USB-C layout is seeded, Puffin symbols are copied into KiCad projects, and
the TVS0500 datasheet was read and cited. Its findings about the TVS0500 are important and are
now a decision for Eli (below).

## Overnight work order

Status: APPROVED by Eli (interim), quoting his chat message of 2026-11-28: "Turn it into
PROTOCOL.md, I would like to run this overnight with minimal interference." This approves an
overnight run with the scope below. It is documentation and planning work only; no product code
changes except item 5's small fix.

1. **Adopt the protocol document.** Commit `PROTOCOL.md` at the repository root exactly as
   provided (the reviewer placed it there). Do not change its content. If you find errors or
   contradictions, list them in the run report as proposed changes; the protocol changes only by
   Eli's approval (PROTOCOL.md §9.6).
2. **Commit the design board as a Library item.** `docs/design/2026-11-28-board.md` (outline) and
   `docs/design/2026-11-28-board.jpg` (image) were placed by the reviewer. Commit them, and add a
   short header to the .md: ID `BRD-2026-11-28`, title, author Eli, date, note that the outline
   flattens cross-links shown in the image.
3. **Write CLAUDE.md (agent onboarding)** at the repository root, following PROTOCOL.md §12:
   reading order (PROTOCOL.md, PUFFIN_SPEC.md, docs/DECISIONS.md, docs/BACKLOG.md, latest
   REVIEW.md and RUN_REPORT.md), run discipline, trust walls, evidence standards, the
   REVIEW/RUN_REPORT channel conventions, and how to run the test suite. Keep it under two pages
   and point to PROTOCOL.md instead of copying it.
4. **Design note `docs/PROTOCOL_IMPLEMENTATION.md`, no code.** How to implement the kernel
   (PROTOCOL.md §3) in this repository, in stages, each stage independently useful:
   a. Library: file layout, ID allocation, item format (front matter fields from §5), an index,
      and search by ID and content via CLI and MCP. How existing artifacts (template citations,
      part sources, DECISIONS entries, run reports, reviews) map into it without rewriting them.
   b. Channel: a message log format with IDs and @mentions; how REVIEW.md/RUN_REPORT.md migrate
      into it; how agents are alerted (what's realistic today: a file the agent reads at start,
      GitHub notifications, scheduled runs). Signals vs approvals stay separate.
   c. Proposals: a proposal record format and the §7 state machine; how Puffin's existing
      proposal ids, history.jsonl and write-back checkpoints map onto it.
   d. Gate: passkey (WebAuthn) signing over content hashes. Survey concrete options (a small local
      web page served by `puffin` using the browser's WebAuthn API; platform authenticators on
      macOS/iOS; approving from a phone), where public keys live, the approval record format, how
      gated steps verify, and the interim mechanism until then. Include a threat model: what an
      agent with repo write access could and couldn't forge under each option.
   e. A stage order with effort estimates, and what each stage replaces in today's workflow.
   Put every choice that needs Eli under a "Decisions for Eli" heading in the note, with options
   and a recommendation.
5. **Puffin spec: flows from the board.** Add a "User journey and flows" section to
   PUFFIN_SPEC.md, taken from BRD-2026-11-28, citing it: the full journey (puffin init → first
   board and block diagram → choose components → templates → KiCad sync → firmware → build and
   flash → hardware-in-the-loop), move-a-pin, add-a-peripheral-via-template, and the proposal state
   machine as defined in PROTOCOL.md §7. Correct two things the board missed, marked as reviewer
   corrections: (a) move-a-pin also has illegal-pin, needs-override and swap branches (the UI
   already shows the statuses), and "puffin.yaml only" ends in the graph-drift warning; (b) rejected
   and stale are separate states. Items the board marks WIP (change something in KiCad, accept an
   AI proposal, undo a mistake, who-edits-what) are listed as open, not invented.
6. **BACKLOG.md:** add `puffin init` (project scaffolding; there is currently no way to start a
   project), protocol implementation stages (pointing to the design note), and on-demand datasheet
   extraction for KiCad library parts (KiCad symbols link datasheets).

Stop when these are done. Do not start implementing the protocol, do not change templates or
parts, and do not act on the decisions below.

## Decisions for Eli

1. **TVS0500 as the VBUS surge option.** Run 3 found its 5 V input limit (datasheet §10) is below
   vSafe5V's 5.5 V maximum, and its slew-rate recommendation (§8.5.3) sits awkwardly with hot-plug
   edges. Reviewer recommendation: drop it as an option rather than ship a choice that violates the
   part's own limits; keep ESD441 as the only VBUS protection until a surge part with stand-off
   ≥ 5.5 V is found and cited.
   Answer:
2. **TVS0500 footprint.** Moot if decision 1 drops it. Otherwise: project-local footprint from TI's
   DRV0006A land pattern, or Eli picks one.
   Answer:
3. **The USB-C template layout.** Seeded and ready (path and steps in run 3's report). Eli tidies it
   in KiCad, then reviews the template's citations and runs `puffin template verify`.
   Answer: (not a question; a reminder)

---

# Review of run 2 (reviewer: Claude, chat session), 2026-11-28

How this file works:
- Code writes docs/RUN_REPORT.md; the reviewer (Claude, in Eli's chat) answers here.
- The reviewer only PROPOSES. Eli approves. An item is actionable only when it is marked as
  approved by Eli (in this file by Eli, or recorded here by the reviewer quoting Eli's approval
  in chat, with the date).
- Items under "Decisions for Eli" are never actionable until Eli has written his answer under
  the item. If an answer is missing, skip it and list it as still open.
- When done, append a new run report to docs/RUN_REPORT.md and stop.

## Summary

Run 2 is good: ESD441 part file with cited ratings, stock DPY footprint checked against TI's land
pattern, honest handling of the TVS0500 TODO, off-grid as an error, rigid stored-layout placement,
and the "/X" vs "X" split-net guard is a real catch. The VRWM reading (5.5 V in the MAX column =
maximum working voltage) is correct.

Note: "continue with the earlier follow-ups" referred to instructions that never reached you, so
parts of the stored-layout item were missed. They're spelled out in full below (item 6).

## Instructions

Status: APPROVED by Eli in chat, 2026-11-27 ("Approved"), covering items 1-7 as written below.

1. Q-A, Puffin symbol library: the writer copies the Puffin symbols it places into the KiCad
   project folder (e.g. hw/robot/Puffin.kicad_sym, only the symbols used) and adds a
   `${KIPRJMOD}/Puffin.kicad_sym` entry named `Puffin` to the project's sym-lib-table when one is
   missing. Both file changes are listed in the proposal/review like any other edit, included in
   the write-back checkpoint (restore undoes them), and the ERC lib_symbol_issues warning for D1
   must be gone afterwards. Never reference parts/symbols/ from a KiCad project: it breaks when
   the project moves to another machine.
2. Q-B: download the TVS0500 datasheet from ti.com (state the size first, as you proposed), keep
   it gitignored, write the extract, and fill tvs0500-ds and the part's ratings and footprint with
   citations.
3. Q-C: reset m4-ui to origin/m4-ui. First confirm every commit currently on m4-ui beyond
   origin/m4-ui is also on m5-authoring, and say so in the report.
4. Q-D: include layout.kicad_sch in content_sha256, so verification covers the drawing. The docs/
   extracts stay excluded.
5. Q-E: KiCad's 0.075 mm DPY corner radius is accepted.
6. Stored layouts, the parts that were missed:
   a. On template load, verify the layout against the template: export the layout's netlist with
      kicad-cli and require its components and connectivity to equal the template's exactly (by
      local refs and template net/port names). A mismatch makes the template fail to load and
      names the difference.
   b. Seed templates/puffin/usb-c-sink-usb2/layout.kicad_sch from the current signal-flow
      placement, drawn in the stored-layout conventions (local refs, template net labels, port
      power symbols), so Eli can open it in KiCad and tidy it. It must pass check 6a.
   c. In the report, give Eli the exact path and step-by-step instructions to open and edit it in
      KiCad standalone (add a minimal .kicad_pro and sym-lib-table next to it if KiCad needs them
      to resolve the symbols, including the Puffin library).
7. Run-1 open questions: Q2 do not flag DNP parts with part-unchosen; Q4 thresholds stay as they
   are; Q5 placement accepted; Q6 U4's duplicate labels accepted for auto-placement; Q7 Eli will
   delete the stray usb-preview.* files himself, leave them alone.

## Decisions for Eli

(none this round)

---

# Review of run 4 (reviewer: Claude, chat session), 2026-11-29

Ordering note: from this section on, the newest review is at the BOTTOM of this file, matching
RUN_REPORT.md (proposed protocol change 4).

How this section works: originally proposed; Eli's answers are recorded below as quotations.

## Review

Run 4 did the overnight order cleanly and stayed in scope: the protocol was committed unchanged,
with corrections proposed rather than made; CLAUDE.md points to the protocol instead of copying it;
the move-a-pin branches in spec section 12 were checked against the code, not described from the
board alone (it found the real swap limitation: the UI has no swap action, and two plain move_pin
ops don't swap). The design note's threat model is the right shape, and its key observation is the
important one: in every option, the weak point is code an agent can edit.

Its five proposed protocol changes are all correct. Change 1 catches a real contradiction in the
reviewer's own text: section 8 forbids agents from creating approval records, yet the interim
mechanism had the reviewer record them.

The decisions in the run-3 section above are out of date: TVS0500 was dropped (98ce2b2) and Eli
tidied the USB-C layout. What remains for the template is Eli's citation review and
`puffin template verify`.

Layout review of docs/previews/usb-c-sink-stored-layout.png (for Eli; polish, not blocking):
- It reads like a real schematic now.
- The CC1/CC2 wires cross the D+/D- wires, and the D+ junction dot sits right next to the CC2
  crossing. A junction beside a crossing is the classic misread spot. Moving R4/R5 below or left
  of the connector removes every crossing.
- The USB_DP_CONN / USB_DM_CONN labels in the connector-side crossover region sit between wires,
  so it's not obvious which wire each names. Connectivity is verified, so it's correct, but
  labels placed at the U4 side (or no labels where wires already connect) would read
  unambiguously.
- C7 and D1 sit above the VBUS line with their ground symbols at the top. Below the rail, with
  ground pointing down, matches the convention rules.

## Instructions

Status: interim approval by Eli, quoted from his chat message of 2026-11-29 (a quotation by the
reviewer, not an approval record; see protocol change 1): "Approve all recommendations. date-slug OK for D1."
This covers instructions 1-4 below and every recommendation under "Decisions for Eli".

1. Commit docs/REVIEW.md. It's part of the record (PROTOCOL.md section 11); leaving it untracked
   loses history.
2. Apply protocol changes 1-5 from run 4 to PROTOCOL.md as v0.2, worded as run 4 proposed, with
   these choices: change 1, the reviewer's entry is a quotation, not an approval record, and the
   interim mechanism becomes GitHub PR approval (see D3); change 3, the signature scope is D5
   option (c); change 4, newest section at the bottom in both files. Add a changelog line at the
   top of PROTOCOL.md.
3. Library stages 1 and 2 from docs/PROTOCOL_IMPLEMENTATION.md (index, search, show, new; MCP
   library_search and library_get; derived IDs for existing artifacts), using the ID format and
   location Eli picks in D1 and D2. No gate or channel work yet.
4. Write a short docs/GITHUB_GATE.md describing the PR-approval workflow for D3 option G3: what a
   gated PR looks like, what the builder does (opens the PR, never approves or merges), what Eli
   does, and the repository settings Eli must make himself (agents must not change repository
   settings). Don't change any GitHub settings.

## Decisions for Eli

D1-D6 are from docs/PROTOCOL_IMPLEMENTATION.md; recommendations are the reviewer's.

- **D1. ID format.** The note recommends (a) PREFIX-NNNN. Caveat: numbering per prefix collides
  when two agents work on parallel branches (both allocate PRP-0008), the same problem the note
  avoided for channel messages, and renumbering breaks citations. Reviewer recommendation: (b)
  PREFIX-YYYY-MM-DD-slug for items created concurrently (messages, proposals, runs, reviews), or
  (a) only if IDs are allocated at merge time by one process.
  Answer: (b) PREFIX-YYYY-MM-DD-slug. Eli: "date-slug OK for D1."
- **D2. Location.** Recommendation: (a) library/ and channel/ at the repository root.
  Answer: (a) library/ and channel/ at the repository root, per recommendation.
- **D3. Signing.** Recommendation: G3 (GitHub PR approval) now, G2 (a passkey page on a domain
  agents can't write) after the spike. Check first: protected branches/rulesets on a PRIVATE
  repository may need a paid GitHub plan. Without enforcement, G3 is only a convention.
  Answer: G3 now, G2 after the spike, per recommendation. The private-repo branch-protection check is Eli's to do; GITHUB_GATE.md must state it.
- **D4. Key pinning.** Recommendation: (b) repo plus a pinned copy on Eli's machine.
  Answer: (b) repo plus a pinned copy on Eli's machine, per recommendation.
- **D5. Which steps need a signature.** Recommendation: (c) verification, write-back
  confirm/restore, DECISIONS entries, protocol changes, plus every agent-authored proposal; Eli's
  own UI edits count as his direct act.
  Answer: (c), per recommendation.
- **D6. Persist UI-edit proposals?** Recommendation: (b) agent-authored and write-back proposals
  only; Eli's UI edits stay in history.jsonl.
  Answer: (b), per recommendation.
- **Protocol changes 1-5 (run 4).** Recommendation: accept all, as in proposed instruction 2.
  Answer: Accept all 1-5, as in instruction 2.
- **USB-C template.** Review its citations, optionally apply the layout polish above, then run
  `puffin template verify`.
  Answer: (reminder; Eli's own task, not an agent's)

---

# Review of runs 5 and 6 (reviewer: Claude, chat session), 2026-11-29

How this section works: everything below is PROPOSED. Nothing here is actionable until Eli
approves it. Under PROTOCOL.md v0.2 a quotation from chat authorizes a run's written scope, never a
gated step.

## Review

- **Run 5 refused to act on unapproved instructions**, because my recorded approval hadn't landed
  yet (Eli's editor had overwritten it). That's the protocol working exactly as designed: no
  approval, no action, and a clear table of what was waiting on what.
- **The USB-C template is verified** (7cbb8f6), by Eli, with `puffin template verify`. First
  verified template in the project.
- **Run 6 did instructions 1-4.** I spot-checked the Library on a scratch copy:
  `puffin library search "USB-C VBUS diode"` ranks the template and the TI sources first,
  `library show DEC-11.4` resolves a derived ID, and `template list` shows the template VERIFIED.
- **v0.2's judgment call is right.** Under v0.2's own rules a protocol change is gated and a
  quotation can't approve a gated step, so "takes effect when Eli approves the PR that carries it"
  is the consistent reading.

## Findings that matter

1. **G3 is not a gate yet.** The builder pushes and opens PRs as Eli's own GitHub account
   (eliw256). Anything holding that token can approve and merge as Eli. Until the builder has its
   own identity (a separate account or a fine-grained token limited to pushing branches and
   opening PRs), a PR approval proves nothing. This is the single most important item in this
   review, and only Eli can fix it.
2. **The repository is public.** Everything committed is world-readable: run reports (including
   local paths such as /Users/blu/...), design notes, the board, Library extracts. The extracts are
   paraphrased facts, which is the right practice for a public repo, but it's worth deciding
   deliberately rather than by default.
3. **PR #6 carries all of M4 and M5 at once.** Approving it is also how v0.2 takes effect. That's
   acceptable this once, because each run was reviewed along the way, but a gate is only as
   strong as the review behind it, and nobody reviews hundreds of commits in one sitting. From
   here on: one PR per gated item or per run.

## Proposed instructions (not yet approved)

1. Push the run-6 commits (and this review) to PR #6.
2. Going forward, open one PR per run on its own branch from main (after PR #6 merges), with the
   run report as the PR description.
3. Next product work, M5 steps 6-7 (MCP tools for templates and the UI "Add block" flow), ending
   with the M5 acceptance test: place the verified USB-C template on U1 from the UI with write-back,
   review, apply, check, gen. Protocol stage 3 (channel) waits until after M5.

## Decisions for Eli

- **Builder identity.** Create a separate identity for agents (a second GitHub account, or a
  fine-grained token scoped to this repo with contents write and pull requests write, no admin) and
  switch the builder's git/gh to it. Then set branch protection on main: require one approving
  review from Eli (CODEOWNERS), no bypass for the builder. See docs/GITHUB_GATE.md.
  Answer:
- **Public or private?** Keep the repo public (paraphrased extracts only, no vendor PDFs, no
  secrets), or make it private (then check whether your plan supports branch protection on private
  repos).
  Answer:
- **Approve PR #6** after instruction 1, which also makes PROTOCOL.md v0.2 take effect.
  Answer:
- **Next work:** M5 steps 6-7 first (reviewer's recommendation), or protocol stage 3 (channel)
  first?
  Answer:

---

# Proposed work orders: roadmap, M5 plan, dev platform (reviewer: Claude), 2026-11-29

Everything below is PROPOSED and not actionable until Eli approves it.

New documents placed by the reviewer (uncommitted), each a Library item with front matter:
- `docs/ROADMAP.md` (BRD-2026-11-29-roadmap): the long-horizon plan. A guide, not a contract.
- `docs/M5_PLAN.md` (BRD-2026-11-29-m5-plan): runs A-D to finish M5.
- `docs/DEV_PLATFORM_BRIEF.md` (BRD-2026-11-29-dev-platform): the brief for a protocol-based dev
  platform (channel, proposals, inbox, agent brief), built as the protocol's second application.

## Instructions

Status: interim approval by Eli, quoted from his chat message of 2026-11-29 (a quotation by the
reviewer, not an approval record; PROTOCOL.md v0.2 §8): "Approve all. I like the name Burrow." Covers the instructions and
decisions in this section. Superseded in detail by the next section's work order.

1. Commit the three documents above unchanged.
2. Execute docs/M5_PLAN.md Run A (MCP tools) and stop, per the plan's ground rules.
3. Separately, when Eli says so: execute docs/DEV_PLATFORM_BRIEF.md step 1 (design note) and stop.

## Decisions for Eli

- **Roadmap:** accept it as the guiding plan (including renumbering HIL from M6 to M10, which
  needs a matching spec and DECISIONS update)?
  Answer: Accepted as the guiding plan, including HIL renumbered to M10 (spec and DECISIONS update via PR, see next section).
- **M5 plan:** approve runs A-D as written (Run B stops for your visual review)?
  Answer: Approved, runs A-D as written.
- **Dev platform:** approve the brief? And order: before, during or after M5? Reviewer
  recommendation: design note now (it's documentation, in parallel with M5 Run A), build after
  M5 Run A, so the remaining M5 runs already use the platform.
  Answer: Approved. Design note done; build after M5 Run A (P7 in the next section).

---

# Review of the dev platform design note, and the next work order (reviewer: Claude), 2026-11-30

## Review of docs/DEV_PLATFORM.md (Burrow)

Strong design. Truth as one file per record with exclusive create and append-only events removes
the overwrite problem at the root. Burrow never writes "Approved"; it only reads it from GitHub.
The CLI and MCP refuse `--as eli`; a test enumerates the whole surface for approve/verify/confirm
paths; the GitHub client is GET-only with no token by default; migration keeps old IDs as aliases;
the threat model names the hole it can't close and bounds it.

Issues (approved below as amendments to the note):
1. Until the builder has its own GitHub identity, nothing can reach Approved: PRs are opened as
   eliw256, and GitHub doesn't let a PR author approve their own PR. The bot identity is a
   prerequisite for Burrow's gate display, not only for the gate. The UI must say so plainly while
   it's missing (e.g. "PRs are authored by the engineer's account: approvals impossible").
2. The sample decision in section c recommends "a fine-grained token scoped to this repository"
   for the builder identity. That's wrong (it was the reviewer's earlier error): a token on Eli's
   account still acts as Eli. Change it to "a separate machine account".
3. Agents can impersonate each other (`--as reviewer` from the builder), which is the
   rubber-stamp failure. Make it visible: show each record's git provenance (committer identity,
   or uncommitted) next to its `from:`, and flag a mismatch once the builder commits as the bot.
4. The reviewer posts from a Linux VM with the repository mounted, not from Claude Code. The
   `burrow` CLI must work there: no server running, no GitHub token, installable with `uv`, no
   macOS-only dependencies. Test it on Linux.
5. Commit docs/REVIEW.md before migrating, so the migration reads committed history.

## Work order

Status: interim approval by Eli, quoted from his chat message of 2026-11-29 (a quotation by the
reviewer, not an approval record; PROTOCOL.md v0.2 §8): "Approve all. I like the name Burrow."
Covers decisions P1-P8 with the reviewer's recommendations, the roadmap, the M5 plan, and the
items below. Gated pieces (DECISIONS entries, protocol changes) still land only when Eli approves
their PR.

Do these in order, one PR per item where it changes code or gated documents:

1. Commit docs/REVIEW.md, docs/ROADMAP.md, docs/M5_PLAN.md and docs/DEV_PLATFORM_BRIEF.md
   unchanged.
2. Record P1-P8 in docs/DEV_PLATFORM.md: P1 name = Burrow; P2 (a) a `burrow/` package in this
   repo that never imports puffin; P3 (a) Svelte 5 + Vite with shared design tokens; P4 (a) runs
   as `runs/RUN-...` records with reports as messages; P5 (a) unsigned answers authorize
   non-gated scope only; P6 (a) unauthenticated GitHub reads, optional read-only token; P7 (a)
   build after M5 Run A; P8 (a) generated views during the transition, then retire. Apply the five
   amendments above to the note.
3. Gated documents, in one PR for Eli's approval: PUFFIN_SPEC.md §6 renumbered per ROADMAP.md
   (HIL becomes M10, M6-M9 as in the roadmap); DECISIONS.md entries for the roadmap and for Burrow
   (P1-P8); PROTOCOL.md §5 one-line change for P4 (`RUN-` names a run; reports are messages).
4. Execute docs/M5_PLAN.md Run A (MCP tools), per its ground rules, with its own PR and report.
5. Burrow step 2: the static prototype of Inbox, Channel and Proposal page, reusing Puffin's
   palette, fonts and dithering rules. Then STOP and give Eli the command to open it. His review
   is the visual spec.

Still open from the runs 5-6 review and only Eli can do them: create the builder's machine account
and switch the builder to it; branch ruleset and CODEOWNERS on main; public vs private; approving
PR #6 (which makes PROTOCOL.md v0.2 take effect).
