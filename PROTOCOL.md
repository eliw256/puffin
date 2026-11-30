# The Protocol, v0.3

Changelog: v0.3 (2026-11-30): §5, `RUN-` names a run, and run reports are messages (Burrow
decision P4); takes effect when Eli approves the PR that carries it. v0.2 (2026-11-29), run 4's changes 1-5, written on Eli's instruction (quoted in
docs/REVIEW.md, "Review of run 4"). Under v0.2's own §7 and §8, a protocol change takes effect
when Eli approves the GitHub PR that carries it. Interim approvals are GitHub PR approvals, and a reviewer's quotation
is not an approval record (§8); connectivity is shared and reconciled (§4); signature scope
(§7); the newest section goes at the bottom of both channel files (§6, §12); `TPL-`/`PRT-` IDs
are references, not file names (§5). v0.1 (2026-11-28): first draft from the design board.

> One source of truth. Many editors. Evidence for every decision. A human signs what matters.

This document defines how people and AI agents work together on long-horizon projects that need
several kinds of expertise (an engineer, a builder agent, a reviewer agent, specialists). Puffin is
the first project that follows it, and Puffin's own design is an instance of it: a square is a kind
of rectangle.

Source: Eli's design board "Puffin Nov 28" (docs/design/2026-11-28-board.md). Status: draft v0.3.
Changes to this document are themselves proposals and need Eli's approval.

---

## 1. Principles

1. **Abstract by default, hood always openable.** Work starts at the block level and gets more
   concrete. Anyone can drop to the lowest level and edit it directly.
2. **Same tools, different authority.** The engineer can do everything an agent can, with the same
   tools. Agents never have capabilities the engineer lacks. The only asymmetry is approval: some
   steps need a human signature.
3. **Deterministic first, AI for judgment.** Anything a rule can decide, a rule decides (validation,
   sync, generation, lint, ERC). AI reads, recalls, proposes, writes tests for rules, and makes
   judgment calls, always with evidence.
4. **Evidence over assertion.** Every decision points to evidence in the Library. "It seemed right"
   is not evidence. "The docs don't say" is an acceptable, honest answer.
5. **Nothing important lives only in a conversation.** Instructions, decisions and answers are
   written into the shared record, in full. No "see above," no "the earlier follow-ups."
6. **Approval is verifiably human.** "Eli said it was OK" is not an approval. A signature only the
   engineer can make is.
7. **Run, don't read.** Reviewers check work by executing it (tests, kicad-cli, renders, real
   hardware), not only by reading it.

## 2. Roles

| Role | Owns | Never |
|---|---|---|
| **Engineer** (Eli) | Design intent, requirements, approvals, signatures, the decision log, part and template verification | Is locked out of any tool |
| **Builder** (e.g. Claude Code) | Implementation, tests, run reports, proposals | Approves, signs, verifies, confirms write-back, writes decisions attributed to the engineer |
| **Reviewer** (e.g. Claude in chat) | Reviews with evidence, proposes instructions, flags decisions | Same as builder; never marks its own proposals approved |
| **Specialist** (future: part extraction, layout, firmware test) | One narrow kind of work | Same as builder |

Agents may disagree with each other. Disagreement between builder and reviewer is escalated (§9),
never settled by the two agents alone.

## 3. The kernel

Every project following this protocol has six parts:

1. **Truth:** what the thing *is* (§4).
2. **Library:** why it is that way, as searchable evidence (§5).
3. **Channel:** one open conversation everyone can read (§6).
4. **Proposals:** changes to the truth, with evidence, waiting for a decision (§7).
5. **Gate:** the human approval, recorded so it can't be forged (§8).
6. **History:** an append-only record of what happened (§11).

Plus **Protocols**: the written rules agents follow so work is consistent (§12).

## 4. Truth

The truth is the set of files that define the design. Every artifact is either *authoritative* for
something, or *derived* from something authoritative. Derived files are marked and never
hand-edited.

**Puffin's truth map:**

| Artifact | Authoritative for | Derived from |
|---|---|---|
| `puffin.yaml` | Components, pins, assignments, constraints, overrides, intent, instances; connectivity (shared, see below) | |
| `.kicad_sch` | Drawing; connectivity (shared, see below) | |
| Templates | Reviewed subcircuits: circuit, layout, citations | Library evidence |
| Part files | Pin data and ratings | Datasheets (Library) |
| Firmware headers | Nothing | `puffin.yaml` (generated) |
| `.puffin/state.json` | Last sync point | Schematic + graph hashes |

**Connectivity is shared and reconciled.** Both `puffin.yaml` and the schematic hold it, and
neither simply derives from the other. Import brings KiCad's changes into the graph; verified
write-back sends Puffin's changes into the schematic; `.puffin/state.json` records the last point
where they agreed, and drift warnings flag either side changing since then.

**Who edits what** (to be completed; see §14):

| Editor | puffin.yaml | Schematic | Templates | Part files | Headers | Approvals |
|---|---|---|---|---|---|---|
| Engineer, UI | edits (via proposals) | via write-back | adds instances | reads | generates | signs |
| Engineer, KiCad | via import | edits | draws layouts | reads | no | no |
| Engineer, editor | edits | edits | edits | edits | never | signs |
| AI over MCP | proposes | proposes write-back | proposes instances | reads | generates | never |
| Builder in repo | proposes (via runs) | proposes | drafts (unverified) | drafts (unverified) | never by hand | never |

## 5. Library

The Library is the shared, searchable store of evidence that agents and the engineer refer to.

**What goes in:** datasheet extracts, templates, part files, decisions, reviews, run reports, test
reports, conversations (channel messages), proposals and their outcomes, design boards.

**Every item has:**
- an **ID** with a type prefix: `SRC-` (source extract), `DEC-` (decision), `REV-` (review),
  `RUN-` (a run: a scoped work order; its report is a message), `TST-` (test report),
  `MSG-` (channel message), `PRP-` (proposal),
  `BRD-` (design board), `TPL-` and `PRT-` (templates and parts, by their existing ids, which
  contain `/`: these IDs are references, not file names);
- a title, author (person or agent), date, and links to related IDs;
- for facts: the source document, location (section, table, page) and whether it was read or is
  `TODO(verify)`.

**Search:** by ID or by content ("USB-C VBUS diode"), through one interface available to the
engineer and every agent (CLI and MCP).

**Rules:**
- Facts are stored as paraphrased extracts with provenance. Vendor PDFs stay local and gitignored.
- Extraction is on demand: a part's datasheet is processed when the part is chosen, reviewed once,
  and cached. No bulk ingestion.
- A fact without provenance is not evidence.

## 6. Channel

One open log, readable by everyone, with **@mentions**.

- A message mentioning a party alerts that party. Every other message is public but alerts nobody;
  it is a **receipt**.
- Every message has an ID (`MSG-…`) so it can be cited.
- Messages are self-contained (Principle 5). A message that depends on context outside the record
  is incomplete.
- **Signals vs approvals.** A message like "@builder you may proceed with PRP-12" is a *signal*.
  It never counts as an approval of anything that needs the gate (§8).

Interim implementation: `docs/RUN_REPORT.md` (builder → all) and `docs/REVIEW.md` (reviewer → all),
with a "Decisions for Eli" section. In both files each new section is appended at the bottom, so
the newest is last. These are the seed of the channel.

## 7. Proposals

A proposal is an agent-written (or engineer-written) change to the truth that needs a human
decision.

**A proposal contains:**
- a summary a different engineer could understand without the conversation;
- the exact change (diffs of every file touched);
- the rationale, concise, with Library IDs as evidence;
- verification results (§10) and risks;
- decisions needed, each phrased as a question with options.

**Which proposals need a signature.** Approved requires the engineer's signature (§8) for:
template and part verification; write-back confirm and restore; decision-log entries; changes to
this protocol; and every agent-authored proposal. The engineer's own edits (in the UI, KiCad or
an editor) are the engineer acting directly (Principle 2): they still pass validation and are
recorded in history, but need no separate signature.

### State machine

| State | Meaning | Next states (who) |
|---|---|---|
| Draft | Being written | Proposed (author) |
| Proposed | Waiting for a decision | Approved (engineer signs), Rejected (engineer), Stale (system), Withdrawn (author) |
| Rejected | A person said no, with a reason | terminal |
| Stale | The truth changed underneath it; nobody judged it | terminal; a new proposal may be created from it |
| Withdrawn | The author pulled it | terminal |
| Approved | Signed by the engineer | Applied (system) |
| Applied | The truth now includes it | Write-back unconfirmed (if it wrote external files), or terminal |
| Write-back unconfirmed | External files (e.g. the schematic) changed, waiting for the engineer to look | Confirmed (engineer), Restored (engineer) |
| Confirmed / Restored | Engineer accepted or reverted the external write | terminal |

Rejected and Stale are different on purpose: one is a judgment, the other is a timing fact.

## 8. The gate: approvals

**What an approval is:** a signature by the engineer over the **content hash** of the exact thing
approved (a proposal, a template version, a decision, a write-back confirmation).

**Target mechanism: passkey signing.** The engineer signs with a passkey (WebAuthn) unlocked by
biometrics. The private key never leaves the engineer's device, so no agent can produce it. The
public key lives in the repository, so anyone, including agents, can verify an approval.

**An approval record contains:** the approved item's ID, its content SHA-256, the decision
(approve / reject, with optional note), timestamp, the signing key's ID, and the signature.

**Rules:**
- An approval binds to content. If the content changes after signing, the approval no longer
  applies.
- Agents never create, edit, move or delete approval records, and never infer approval from
  wording, silence or a chat signal.
- Every gated step checks for a valid signature before proceeding.

**Interim mechanism (until passkeys exist), explicitly weaker:** an approval is a GitHub PR
approval from the engineer's account on the PR that carries the change (docs/GITHUB_GATE.md).
Its strength rests on the engineer's GitHub account and on branch protection, which only the
engineer configures. A reviewer may quote the engineer's message verbatim, with its date, in
`docs/REVIEW.md`. That quotation is not an approval record: it authorizes a run's written scope,
and never a gated step. Interim approvals are labeled "interim".

## 9. Escalation

An agent proceeds on its own, leaving a receipt in the channel, **unless** the change:

1. is physical or irreversible (fabricating a board, ordering parts, deleting data or history);
2. changes design intent, requirements, or a decision in the log;
3. lacks evidence in the Library, or the evidence conflicts;
4. touches a trust wall (§12);
5. is something builder and reviewer disagree on;
6. changes this protocol, a verified template, or a verified part;
7. spends money or touches credentials or security settings.

Any of these goes to the engineer as a decision, phrased as a question with options and evidence.
When in doubt, escalate.

## 10. Evidence standards

| Kind of change | Required proof |
|---|---|
| Code | Tests pass (full suite), new behavior has tests, lint/type checks clean |
| Schematic edit | kicad-cli verification of connectivity, ERC before/after, a rendered image |
| Electrical claim | A Library citation with location; otherwise "the docs don't say" |
| Part or template | Every value cited and read (no `TODO(verify)` left) before it can be verified |
| UI change | A screenshot or recorded interaction of the changed state |
| Firmware | Builds; behavior checked on hardware when hardware-in-the-loop exists |

A review that only reads is labeled as such.

## 11. History

Append-only. Records proposals and their outcomes, approvals, applied changes, write-back
confirmations and restores, run reports and reviews. Nothing in history is rewritten; corrections
are new entries.

## 12. Trust walls and agent protocols

**Agents must never:** verify templates or parts, confirm or restore write-backs, approve or sign
anything, edit approval records, write decision-log entries attributed to the engineer, weaken a
gate or a check, or act on an unapproved item that requires the gate.

**Agent onboarding (read in this order):** this protocol; the project spec; the decision log; the
backlog; the latest review and run report (the newest section is at the bottom of each).

**Run discipline:**
- One run has one written scope. Stop conditions are part of the scope.
- Unattended runs make no decisions on the engineer's behalf. Anything that needs one becomes a
  question in the report.
- Every run ends with a report: commits, what was done per item, test results, findings, blocked
  items, open questions.
- Never push or merge unless the scope says so.

## 13. Settings

Engineering margins are explicit settings in the truth, never hidden constants: for example a
voltage safety factor for rating checks, or a derating rule for ceramic capacitors under DC bias.
Each setting has a default, a unit and a citation or recorded decision for its value.

## 14. Open items

- The who-edits-what matrix (§4) needs Eli's review, cell by cell.
- Escalation rules (§9) are a first draft.
- Passkey signing: implementation design pending (library, storage of public keys, how the CLI/UI
  requests a signature, approving from a phone).
- Library storage and search: format and index pending. Inspiration worth studying: rule engines
  that store facts linked to evidence and derive new facts without an LLM. Self-modifying agents
  are out of scope: they conflict with verifiability.
- The channel: the @mention chat itself (beyond the interim files).

## 15. Extraction

The protocol will become its own engine/library **after its second real use**, not before. Until
then it is written down here, Puffin follows it, and the development harness follows it. When two
users share it, the shape of the engine will be clear.
