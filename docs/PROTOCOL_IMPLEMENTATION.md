# Implementing the protocol kernel in Puffin: design note

Status: draft, no code. Written 2026-11-28 by the builder (Claude Code) for the overnight work
order in docs/REVIEW.md, item 4. Implements PROTOCOL.md §3 (the kernel) in this repository, in
stages, each useful on its own. Choices that need Eli are collected at the end under "Decisions
for Eli", each with options and a recommendation.

**Evidence note.** The repository facts here were read from the code on 2026-11-28. The
statements about WebAuthn, passkeys and platform behaviour (§d) come from general knowledge, not
from Library sources. They are marked *(unverified)* and get checked in the gate stage's first
step, a spike, before anything depends on them.

## What exists today

| Kernel part | What Puffin has now | Where |
|---|---|---|
| Truth | `puffin.yaml`, KiCad schematics, templates, part files, generated headers | PROTOCOL.md §4 table |
| Library | Paraphrased extracts per template/part (`docs/*.md`), citations inside `template.yaml`, `sources:` and `cites:` in part files, DECISIONS.md, the design board | scattered; no IDs, no index |
| Channel | REVIEW.md (reviewer) and RUN_REPORT.md (builder) | `docs/` |
| Proposals | `propose_edit` / `propose_template` / `propose_import_kicad` return a `proposal_id` (`p_` + 12 hex, deterministic over base hash, ops and extras); in server memory only, at most 64, single use | `puffin/mcp/service.py` (`Proposal`, `_proposal_id`, `_register`) |
| Gate | None that can't be forged. Applying a proposal is one call; write-back confirm is a CLI/UI step anyone with the repo can run | `apply_edit`, `writeback_confirm` |
| History | `.puffin/history.jsonl`: one line per applied proposal (time, tool, proposal_id, kind, ops, summary, sha256, undo ops). Undo appends a new inverse proposal; nothing is rewritten | `service._append_history`, `propose_undo` |
| Write-back state | `.puffin/backup/checkpoint.json` plus saved copies; `confirm` deletes it, `restore` puts files back | `puffin/kicad/checkpoint.py` |

Two gaps matter most: approval and application are one step (there is no "Approved" state, and
nothing checks who approved), and proposals vanish on restart, so a proposal can't be reviewed
later or by someone else.

## a. Library

**Goal:** every piece of evidence has an ID, and one search (CLI and MCP) finds it by ID or by
content.

**Layout.** Items stay where they live today. A new top-level `library/` holds only what has no
natural home (standalone source extracts, test reports, imported conversations) plus the derived
index:

```
library/
  index.jsonl          # DERIVED: one line per item, rebuilt by `puffin library index`
  sources/SRC-....md   # extracts that belong to no single part or template
  tests/TST-....md     # test reports (e.g. hardware-in-the-loop runs, later)
```

**Item format.** Markdown with YAML front matter, as BRD-2026-11-28 now has:

```yaml
---
id: SRC-2026-11-27-ti-esd441-datasheet   # PREFIX-YYYY-MM-DD-slug (decision D1)
title: "TI ESD441 datasheet: points used"
author: Claude Code          # person or agent
date: 2026-11-27
links: [PRT-ti/esd441-dpy, TPL-puffin/usb-c-sink-usb2]
source: {document: "TI SLVSH26C Rev. C", url: "https://www.ti.com/lit/ds/symlink/esd441.pdf"}
status: read                 # read | TODO(verify)   (facts only)
---
```

**ID allocation (decision D1, as built).** New items get `PREFIX-YYYY-MM-DD-slug`, from the
date and the title. There's no counter to collide on parallel branches. `puffin library new`
refuses an ID that already exists, and the index build refuses duplicate IDs, so a collision
after a merge is caught. Templates and parts keep their ids: `TPL-puffin/usb-c-sink-usb2`,
`PRT-ti/esd441-dpy` (PROTOCOL.md §5).

**Mapping existing artifacts without rewriting them.** The indexer reads each kind where it is
and assigns a stable *derived* ID:

| Artifact | Derived ID | Content indexed |
|---|---|---|
| Template | `TPL-<id>` | title, summary, notes, component roles |
| Template citation | `SRC-<template id>#<citation key>` (e.g. `SRC-puffin/usb-c-sink-usb2#typec-rd`) | document, location, note, read or TODO(verify) |
| Template extract `docs/*.md` | `SRC-<template id>/<file stem>` | the text |
| Part file | `PRT-<id>` | `sources:`, pin descriptions, `pin_ratings` with their `cites` |
| DECISIONS.md | `DEC-<section>` per `##`/table row (e.g. `DEC-11.4`) | the entry text |
| RUN_REPORT.md | `RUN-<date>-<slug of the heading>` per `#` heading | the section |
| REVIEW.md | `REV-<date>-<slug of the heading>` per `#` heading | the section |
| Design board | its front-matter `id` | the outline |

New items get real front matter; old ones keep derived IDs until someone chooses to give them
front matter. Derived IDs are stable as long as the heading or key doesn't change; the index
records a content hash so a changed item is visible.

**Search.** `puffin library search "USB-C VBUS diode"` and `puffin library show SRC-...`, plus MCP
tools `library_search` and `library_get` with the same results. First version: in-process
keyword search with BM25 ranking over title and body, no new dependency. Embeddings or a rule
engine (PROTOCOL.md §14 mentions both) come later, only if keyword search proves too weak.

**Useful on its own:** agents and Eli can cite and find evidence by ID immediately; run reports
can say "per SRC-puffin/usb-c-sink-usb2#pd-vsafe5v" instead of quoting.

## b. Channel

**Goal:** one open log with IDs and @mentions, replacing the two hand-edited files.

**Format.** One Markdown file per message under `channel/YYYY/MM/MSG-NNNN.md`, front matter plus
body:

```yaml
---
id: MSG-0042
from: builder                # eli | reviewer | builder | <specialist>
to: [eli]                    # the @mentions; empty means a receipt
date: 2026-11-29T07:10:00Z
re: [PRP-0007, RUN-2026-11-28-3]
kind: report                 # message | report | review | work-order | question
---
```

One file per message avoids merge conflicts between agents writing at the same time (the M3 note
already found that append-only files conflict on merge). `puffin channel` renders the log as one
page; REVIEW.md and RUN_REPORT.md become generated views of `kind: review` and `kind: report`
messages, so nothing that reads them today breaks.

**Migration.** Each existing `# Review ...` and `# ... report` section becomes one message file
with its derived ID kept as an alias. After that, new reviews and reports are written as messages.

**Alerting, realistically today:**
1. *At start:* every agent run begins with `puffin channel inbox --for builder`, listing unread
   messages that mention it. CLAUDE.md would say so. Works now, needs nothing external.
2. *GitHub:* mirror messages that mention @eli to a GitHub issue comment or discussion, so Eli's
   phone gets a notification. Needs a token with issue scope (a credential: escalation rule 7).
3. *Scheduled runs:* a scheduled agent (cron, or Claude Code's scheduled tasks) wakes, reads its
   inbox and acts within its standing scope. Realistic for review runs; risky for anything gated.

**Signals vs approvals.** A message can be a signal ("@builder proceed with PRP-12"). The channel
never stores approvals; those live in the gate's records (§d), and no channel message changes a
proposal's state past Proposed.

**Useful on its own:** cited, self-contained messages with IDs; no more "see above".

## c. Proposals

**Goal:** proposals are durable records with the §7 state machine, so they can be reviewed later
and by others, and so approval is a separate step from applying.

**Record.** `proposals/PRP-NNNN/` holds:
- `proposal.md`: front matter (`id`, `state`, `author`, `created`, `base` hashes of every file
  it depends on, `links`) and the human summary, rationale with Library IDs, risks and decisions
  needed;
- `ops.json`: the exact ops (the same JSON `propose_edit` takes today);
- `diffs/`: the `puffin.yaml` diff and any schematic diff, plus the rendered preview;
- `verification.json`: validation, kicad-cli verification, ERC and lint results;
- `events.jsonl`: append-only state changes, each with time, actor and reason.

The content hash that approvals sign is the SHA-256 of a canonical JSON of `ops.json`, the `base`
hashes and the diffs. Any change to them makes a new hash, so an old approval no longer applies.

**State machine.** As PROTOCOL.md §7. How today's pieces map:

| State | Today | Change needed |
|---|---|---|
| Draft | a `propose_*` call in progress | none |
| Proposed | an in-memory `Proposal` | persist it as a record |
| Stale | `stale-proposal` error at apply time | mark the record Stale when its `base` hashes no longer match (checked on read) |
| Rejected | discarding the proposal in the UI (no record) | an explicit reject with a reason |
| Withdrawn | not modelled | author withdraws |
| Approved | not modelled; folded into apply | a valid approval record exists (§d) |
| Applied | `apply_edit` succeeds; history line written | apply requires Approved (for gated kinds) |
| Write-back unconfirmed | `.puffin/backup/checkpoint.json` exists | link the checkpoint to the PRP id |
| Confirmed / Restored | `writeback confirm` / `writeback restore` | gate both (§d); record the outcome |

`history.jsonl` stays the system-wide append-only history and gains the PRP id on each line.
Proposal ids stay deterministic: PRP numbers are allocated when a draft is first saved, and the
existing `p_…` hash is kept as the content id inside the record.

**Which proposals need the gate** is a policy (Decisions D5). Gating every pin move would make
the UI unusable without a phone tap per edit.

**Useful on its own:** reviewable, citable proposals that survive restarts, with Rejected and
Stale recorded, even before signing exists.

## d. Gate

**Goal:** an approval only Eli can make, bound to content, checkable by anyone (PROTOCOL.md §8).

**Approval record.** `approvals/APR-NNNN.json`, never edited after it's written:

```json
{"item": "PRP-0007", "content_sha256": "…", "decision": "approve", "note": "",
 "time": "2026-11-29T08:02:11Z", "key_id": "eli-macbook-2026", "scheme": "webauthn-es256",
 "authenticator_data": "…", "client_data_json": "…", "signature": "…"}
```

**How WebAuthn fits** *(unverified, check in the spike)*. A WebAuthn assertion signs the
authenticator data together with a hash of the client data, and the client data contains a
challenge chosen by the page. If the challenge is the item's content hash, the assertion is a
signature over exactly what was approved. Verifying needs only the public key, so it works
offline, in tests and in CI. Python can verify ES256 signatures with the `cryptography` package,
and a dedicated WebAuthn verifier library also exists.

**Options for where Eli signs:**

| Option | How | Phone | Notes *(unverified where marked)* |
|---|---|---|---|
| G1. Local page served by `puffin` | `puffin approve PRP-7` opens `http://localhost:…/approve`, which shows the summary and diff and asks for the passkey | Only through the browser's cross-device sign-in (QR code to the phone) *(unverified)* | WebAuthn needs a secure context; localhost counts *(unverified)*. The page's code is in this repo, so an agent can change it. |
| G2. Static page on a domain the agents can't write | A small page on its own repo or domain; Puffin produces the content hash and a summary; Eli opens the page on any device and signs; the page outputs the approval record | Native: open the link on the phone and use Face ID or Touch ID with a synced passkey *(unverified)* | The passkey is bound to that domain. The record is copied back (pasted, or fetched by `puffin`). |
| G3. GitHub PR approval | Each gated proposal is a PR; Eli's review approval is the record | Native, through the GitHub app | Strength rests on Eli's GitHub account and branch protection. No content hash is signed; the approval binds to a commit SHA. |
| G4. Signed git commit | Eli signs a commit adding the approval (SSH or GPG key, possibly hardware-backed) | Awkward | Strong if the key is hardware-backed; high friction. |

**Where public keys live.** In the repository at `approvals/keys/<key_id>.json`, so anyone can
verify. Adding or changing a key is itself gated: it must be signed by an existing key, or, for
the first key, committed by Eli in a commit protected by branch rules. Puffin also keeps a pinned
copy outside the repo (`~/.config/puffin/keys/`) and warns when the repo's keys differ from it.

**How gated steps verify.** `apply_edit` (for gated kinds), `template verify`, `writeback confirm`
and `writeback restore` look up an approval record whose `item` and `content_sha256` match, check
the signature against a trusted key, and refuse with a clear message otherwise. Tests use a test
key pair generated in a fixture; production code never accepts a test key unless a test flag is
set.

**Threat model.** For an agent with write access to the repository:

| Attack | G1 local page | G2 separate page | G3 GitHub PR | G4 signed commit |
|---|---|---|---|---|
| Write a fake approval record | Can't: no private key | Can't | Can't produce Eli's review | Can't sign |
| Replace the public key in the repo | Can, unless keys are pinned outside the repo or protected by branch rules | Same | Not applicable | Can't change Eli's GitHub-registered key |
| Edit the verifier to skip checks | Can; caught only by CI on a protected branch, or by Eli's pinned verifier | Same | Branch protection enforces it server-side | Same as G1 |
| Show Eli one thing and hash another | Can: it controls the page code | Harder: the page computes and shows the hash of what it displays, and its code is out of the agent's reach | Eli reviews GitHub's own diff view | Eli signs what git shows |
| Replay an old approval | Can't: bound to the content hash | Can't | Bound to commit SHA; new commits dismiss approvals if configured | Can't |
| Delete or hide approvals (denial) | Can; git history keeps them | Same | Can't delete GitHub's record | Git history keeps them |

None of these stop an agent from being careless; they stop it from approving on Eli's behalf.
The weakest point in every option is code the agent can edit, so the verifier and keys should be
checked somewhere the agent can't write: a protected branch's CI, or Eli's machine.

**Interim, until the gate exists.** Unchanged from PROTOCOL.md §8: approvals quoted verbatim with
date in REVIEW.md, labeled interim; GitHub PR approvals from Eli's account are acceptable. Puffin
code does not check interim approvals; the trust walls carry the weight.

## e. Stage order

Estimates are in builder runs (one focused run, overnight or a working session), assuming the
current test discipline. They are rough.

| Stage | Delivers | Effort | Replaces in today's workflow |
|---|---|---|---|
| 1. Library index and search (read-only) | `puffin library index/search/show`, MCP `library_search`/`library_get`, derived IDs for existing artifacts | 1–2 runs | grepping docs; quoting sources in full in reports |
| 2. Library items with front matter | `puffin library new`, ID allocation, `library/sources` | 1 run | ad-hoc extract files with no IDs |
| 3. Channel | message files, inbox, rendered REVIEW/RUN_REPORT views, migration of existing sections | 1–2 runs | hand-edited REVIEW.md and RUN_REPORT.md |
| 4. Persistent proposals and the state machine | proposal records, Rejected/Stale/Withdrawn, links to history and checkpoints; UI shows states | 2–3 runs | in-memory proposals lost on restart; reject leaves no trace |
| 5. Gate spike | a throwaway check of the chosen signing option on Eli's Mac and phone; verify every *(unverified)* point above | 1 run plus Eli's time | nothing yet; it de-risks stage 6 |
| 6. Gate | approval records, key management, verification in gated steps | 2–3 runs | "Eli said it was OK"; interim quoted approvals |
| 7. Alerts | GitHub mirroring of @eli messages, scheduled review runs | 1 run | Eli checking files manually |

Stages 1–4 need no decisions about cryptography and are useful immediately. Stage 6 waits for
D3–D5.

## Decisions for Eli

**Answered 2026-11-29** (docs/REVIEW.md, "Review of run 4", interim, quoting Eli: "Approve all
recommendations. date-slug OK for D1."):
- D1: (b), `PREFIX-YYYY-MM-DD-slug`.
- D2: (a), `library/` and `channel/` at the root.
- D3: G3 now, G2 after the spike.
- D4: (b).
- D5: (c).
- D6: (b).

Stages 1 and 2 are built (`puffin/evidence`). The options below are kept as they were written.

- **D1. ID format.** (a) `PREFIX-NNNN`, numbered per prefix; (b) `PREFIX-YYYY-MM-DD-slug`;
  (c) content-hash prefixes. *Recommendation: (a)* for short, citable IDs, with derived IDs for
  existing artifacts as in §a.
- **D2. Where new Library items and channel messages live.** (a) `library/` and `channel/` at the
  repository root; (b) under `docs/`; (c) a separate repository shared across projects.
  *Recommendation: (a)*; move to (c) when the protocol is extracted (PROTOCOL.md §15).
- **D3. Signing option.** G1, G2, G3 or G4 above, or G3 now and G2 later. *Recommendation: G3
  as the next interim step* (it needs no code and works from your phone today), *then G2 after
  the spike*, because it is the only option where the page you sign on is out of agents' reach.
- **D4. Where trusted keys are pinned.** (a) repo only, protected by branch rules; (b) repo plus
  a pinned copy on your machine; (c) only on your machine. *Recommendation: (b).*
- **D5. Which steps need a signature.** (a) everything that changes the truth; (b) template and
  part verification, write-back confirm/restore, DECISIONS entries and protocol changes, while
  ordinary edits applied by you in the UI count as your own act; (c) as (b) plus every
  AI-authored proposal. *Recommendation: (c).* Your own UI edits are you acting directly
  (Principle 2), while anything an agent wrote waits for your signature.
- **D6. Persist proposals for UI edits too?** Every drag in the UI creates a proposal. (a)
  persist all; (b) persist only agent-authored and write-back proposals. *Recommendation: (b)*,
  with your UI edits still recorded in history.jsonl as now.
