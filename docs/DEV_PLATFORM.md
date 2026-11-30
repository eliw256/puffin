# Dev platform: design note

Status: approved, with amendments (docs/REVIEW.md, "Review of the dev platform design note",
2026-11-30; interim, quoting Eli 2026-11-29: "Approve all. I like the name Burrow."). Decisions
P1–P8 are recorded at the end; the reviewer's five amendments are applied and marked
**[amendment N]**. Written 2026-11-29 by the builder (Claude Code), amended 2026-11-30.

Step 1 of the brief (`docs/DEV_PLATFORM_BRIEF.md`, BRD-2026-11-29-dev-platform), written on Eli's
instruction in chat on 2026-11-29: "We are going to build the dev platform. Read
DEV_PLATFORM_BRIEF.md in full, write the design note, then stop for approval."

Nothing here is built yet. The static prototype (brief step 2) is next. The name is **Burrow**
(P1).

## a. What it is

Burrow is a local workspace over the protocol's files. Eli uses a web UI. Agents use a CLI and an
MCP server. All three call one service layer (Principle 2), as Puffin's UI, CLI and MCP call
`PuffinService`. It covers protocol stage 3 (the channel) and stage 4 (persistent proposals),
plus runs, an inbox and the agent brief. The Library comes from stages 1–2.

It replaces three habits of today's workflow:
- **Hand-edited REVIEW.md and RUN_REPORT.md.** These caused a review to be overwritten twice by an
  editor holding an old copy.
- **Eli relaying "go read the review" between sessions.** An instruction was lost that way once.
- **"Read CLAUDE.md, then the newest section of REVIEW.md."** The agent brief replaces this.

## b. Where the code lives

**Recommendation: a top-level package `burrow/` in this repository, beside `puffin/`, that never
imports `puffin`.** A test enforces that. It moves to its own repository when the kernel settles,
which PROTOCOL.md §15 expects after this second use.

- **Why not a new repository now:**
  - The first real user is this repository, and its files (`channel/`, `library/`, `proposals/`)
    live here.
  - One test suite, one CI and one PR flow while the formats are still moving.
  - Extraction stays cheap because of the import rule.
- **Packaging:** the same `pyproject.toml` ships both packages, with one new console script,
  `burrow`. The UI is a second Vite + Svelte 5 app in `burrow/web/`, built the way Puffin's is.
- **Reuse, not rewrite:**
  - **Library:** the generic parts of `puffin/evidence` move into `burrow/library/` unchanged:
    front-matter items, the index over `library/` and `docs/`, BM25 search and `new`. Puffin's
    template, citation and part sources become a Puffin extension (§i). The `puffin library`
    CLI and the MCP tools keep working by calling Burrow's code.
  - **Security:** the server guard (Host, Origin and token checks, security headers) is copied
    from `puffin/web/server.py`. It's about 60 lines, and copying keeps the import direction clean.
  - **Look:** the design tokens (palette, fonts, dither patterns, PUFFIN_SPEC.md §7) move to
    `burrow/web/theme/`, and Puffin's UI imports them from there. Puffin may depend on Burrow; the
    reverse is never allowed.

## c. Files: the truth stays in the repository

All records are Markdown with YAML front matter, one file per record. A record is written once
with an exclusive create (`O_EXCL`) and never edited in place. A correction or a state change is a
new file. Two writers can never overwrite each other, and git is the history.

```
channel/2026/11/MSG-2026-11-29-builder-run-6-report.md
runs/RUN-2026-11-30-m5-run-a-mcp-tools.md
proposals/PRP-2026-11-30-builder-add-usb-block/
    proposal.md
    events/2026-11-30T09-12-03Z-builder-proposed.md
    diffs/…            (and any files an extension adds)
library/…              (stages 1-2, unchanged)
burrow.toml            (configuration: parties, the GitHub repository, extensions)
```

**IDs (D1).** `PREFIX-YYYY-MM-DD-slug`. Messages and proposals put the author in the slug
(`MSG-2026-11-29-reviewer-review-of-runs-5-6`), so two parties writing on one day don't collide.
If a file with that name exists, the writer adds `-2`, `-3` and so on, still with an exclusive
create. On parallel branches the same ID can only arise if one party writes two records with the
same title on the same day. The index build refuses duplicates, as it does now, so that is caught
at merge.

### Message (`channel/YYYY/MM/MSG-….md`)

```yaml
---
id: MSG-2026-11-29-reviewer-review-of-runs-5-6
from: reviewer            # a party from burrow.toml: eli | reviewer | builder | <specialist>
to: [eli]                 # the @mentions; empty means a receipt (alerts nobody)
date: 2026-11-29T18:40:00Z
kind: review              # message | review | report | work-order | question | answer
re: [RUN-2026-11-29-…, PRP-…, commit:3b12c40]  # links: Library IDs, records, commits
aliases: []               # migrated sections keep their old derived IDs here
signed: false             # always false until the passkey gate (stages 5-6)
decisions:                # only on kind: question/review: each answerable separately
  - id: d1                # cited as MSG-…#d1
    question: "Builder identity: create a separate GitHub identity for agents?"
    options: [a separate account, a fine-grained token]
    recommendation: "a separate machine account"   # [amendment 2]
---
Body in Markdown. Self-contained: no "see above".
```

An answer is a message from Eli, with `kind: answer`, `answers: [MSG-…#d1]` and `signed: false`.
The UI shows every Eli-authored message with the label **unsigned (interim)**. A decision is open
until an answer message cites it.

### Run (`runs/RUN-….md`)

```yaml
---
id: RUN-2026-11-30-m5-run-a-mcp-tools
title: "M5 Run A: MCP tools"
from: reviewer             # who wrote the work order
date: 2026-11-30
scope: |                   # the written scope, self-contained
  ...
stop: |                    # stop conditions, part of the scope (PROTOCOL.md §12)
  ...
gated: false               # true if the run's result needs a PR approval to land
authorized_by: []          # answer messages that authorize it: MSG-…#d3 (interim, unsigned)
pr: null                   # owner/repo#N once the run's PR exists
---
```

A run's state is derived, not stored:
- **proposed:** no authorizing answer yet;
- **authorized:** an Eli answer cites it;
- **reported:** a `kind: report` message has `re:` set to it;
- **landed:** for a gated run, its PR is approved at the head commit and merged.

PROTOCOL.md §5 used `RUN-` for run reports. Here `RUN-` is the run itself, and the report is a
message (decision P4).

### Proposal (`proposals/PRP-…/`)

`proposal.md` follows PROTOCOL.md §7 and docs/PROTOCOL_IMPLEMENTATION.md §c:
- front matter: `id`, `title`, `from`, `date`, `base` (hashes of the files it depends on),
  `links`, `pr`, and `decisions` (as on messages);
- body: summary, rationale with Library IDs, risks.

Diffs and verification results sit beside it. An extension may add its own files, such as
Puffin's `ops.json` and render.

**State is a sequence of event files** in `events/`, one per transition, never edited. The
current state is the latest valid event, with the gated ones checked against GitHub:

| Transition | Who | Record |
|---|---|---|
| Draft → Proposed | author | event file |
| Proposed → Withdrawn | author | event file |
| Proposed → Stale | system | computed: a `base` hash no longer matches; the UI and brief show it, no file needed |
| Proposed → Rejected | Eli | event file plus an answer message (unsigned); or the PR closed or changes requested |
| Proposed → Approved | Eli | **read from GitHub only:** an approving review by the engineer's account at the PR's head commit; Burrow never writes this state |
| Approved → Applied | system | PR merged (read from GitHub) |
| Applied → Write-back unconfirmed → Confirmed / Restored | Eli | status from an extension (Puffin's checkpoint); confirm and restore stay Puffin commands that only Eli runs |

## d. Service and API

**`WorkspaceService`** (Python) is the only place behaviour lives. The CLI, MCP and HTTP are thin
layers over it, as with `PuffinService`.

| Method | CLI (`burrow …`) | MCP tool | HTTP |
|---|---|---|---|
| `inbox(party)` | `inbox --as P` | `inbox` | `GET /api/inbox` |
| `channel(party?, re?, text?, kind?)` | `channel …` | `channel_search` | `GET /api/channel` |
| `get(id)` | `show ID` | `get_record` | `GET /api/record/{id}` |
| `post(from, to, kind, body, re, decisions?)` | `post --as P …` | `post_message` | `POST /api/messages` (UI posts as eli only) |
| `answer(decision_ref, text)` | none: Eli's only path is the UI | none | `POST /api/answers` |
| `proposals(state?)` / `proposal(id)` | `proposals`, `show` | `list_proposals`, `get_record` | `GET /api/proposals…` |
| `propose(…)`, `withdraw(id)` | `propose`, `withdraw` | `propose`, `withdraw_proposal` | `POST` (author only) |
| `runs(state?)` / `run(id)` | `runs`, `show` | `list_runs`, `get_record` | `GET /api/runs…` |
| `brief(party)` | `brief --as builder` | `brief` | `GET /api/brief` |
| `library_search` / `library_get` | `library …` | the same tools as Puffin | `GET /api/library…` |
| `github_status()` | `github` | `github_status` | `GET /api/github` |
| `migrate(dry_run)` | `migrate` | none | none |
| `render_views()` | `views` | none | none |

**What doesn't exist anywhere, by design** (PROTOCOL.md §12): approve, sign, verify a template or
part, confirm or restore a write-back, mark a run authorized, or write an `Approved` event. A test
enumerates every CLI command, MCP tool and HTTP route and fails if any of them reaches these.

**Parties.** `burrow.toml` lists the parties. The CLI and MCP refuse `--as eli`. Eli-authored
records come only from the UI, and they are all unsigned, because a local page can't prove who
typed (§j).

**Provenance [amendment 3].** Any agent can claim any other agent's name (`--as reviewer` from
the builder). That's the rubber-stamp failure: a builder approving its own work as the reviewer.
Burrow makes it visible rather than pretending to prevent it:
- every record shows its **git provenance** next to its `from:`: the identity that committed the
  file, or "uncommitted";
- `burrow.toml` maps parties to expected committer identities, for example builder → the
  builder's machine account once it exists;
- a record whose committer doesn't match its `from:` is flagged in the UI, the brief and
  `burrow check`.

Until the builder commits as its own account, every record is committed as Eli's identity, and
the UI says that provenance can't tell the parties apart yet.

**Where the CLI runs [amendment 4].** The reviewer posts from a Linux VM with the repository
mounted, not from Claude Code. The `burrow` CLI therefore needs:
- no running server;
- no GitHub token;
- installation with `uv`;
- no macOS-only dependencies (only the standard library, `ruamel.yaml`, `pydantic`; the server
  pieces are imported only by `burrow ui`).

The CLI writes records directly to the files, with exclusive create. The test suite runs on Linux
as well as macOS: a CI job or a container run, recorded in the run report.

## e. The UI (brief step 2 prototypes it first)

- **Inbox (home):** what needs the current party.
  - For Eli: unanswered decisions, proposals and runs waiting for his decision, PRs waiting for
    his review (from GitHub), and messages that mention him.
  - One line of context each, with a link.
- **Channel:** the log, newest last (PROTOCOL.md v0.2 §6), filterable by party, linked item, kind
  and text.
  - Every message shows its ID, author, date, the linked items rendered as chips, and the
    **unsigned (interim)** label on Eli's messages.
- **Proposals:** a board by state. A proposal page shows:
  - the summary, the diffs and the evidence (Library items rendered inline);
  - verification results and extension panels (§i);
  - each decision with an answer field;
  - the GitHub approval state: approved at which commit, whether that's still the head, merged.
- **Runs:** scope, stop conditions, derived state, the authorizing answer and the report. "Start
  run" shows the agent brief for that run, to paste into a session.
- **Library:** browse and search over the existing index.
- **Live updates:** like Puffin's UI, the server watches the record folders and pushes a refresh
  over server-sent events. There is no other push.

## f. The agent brief

`burrow brief --as builder`, or the `brief` MCP tool, prints Markdown, or JSON with `--json`. It
replaces "read CLAUDE.md, then the newest section of REVIEW.md":

```
# Brief for builder: 2026-11-30T08:00Z, repo at 3b12c40 (m5-authoring)

## Read first
PROTOCOL.md v0.2 · PUFFIN_SPEC.md · docs/DECISIONS.md · docs/BACKLOG.md · CLAUDE.md

## Actionable now
- RUN-2026-11-30-m5-run-a-mcp-tools: "M5 Run A: MCP tools"
  authorized by MSG-2026-11-30-eli-answer-…#d2 (Eli, unsigned, interim: scope only)
  scope: …   stop: …   gated: yes → open a PR; Eli approves on GitHub

## Open, not actionable (listed so you don't ask)
- RUN-…: proposed, no authorizing answer
- MSG-…#d1 "Builder identity": waiting for Eli's answer

## Mentions of you since your last post
- MSG-2026-11-29-reviewer-…: "@builder …"

## Rules
Trust walls: PROTOCOL.md §12. Gated steps need Eli's PR approval (docs/GITHUB_GATE.md).
```

The rule it enforces: nothing appears under "Actionable now" without an Eli answer citing it.
Anything gated also shows its PR requirement. An unanswered decision only ever appears under
"Open". "Since your last post" needs no read-state file: it is computed from the channel.

## g. Migrating REVIEW.md and RUN_REPORT.md

0. **[amendment 5]** docs/REVIEW.md must be committed first (it is, since work-order item 1), so
   the migration reads committed history, not a working copy an editor may overwrite.
   `burrow migrate` refuses if either file has uncommitted changes.
1. `burrow migrate --dry-run` lists what would be created.
   - Each REVIEW.md `#` section becomes a `kind: review` message from the reviewer; each
     RUN_REPORT.md `#` section becomes a `kind: report` message from the builder.
   - The dates come from the headings. The bodies are kept verbatim.
   - The old derived IDs (`REV-2026-11-29-…`, `RUN-2026-11-27-…`) go in `aliases`, so existing
     citations still resolve.
2. **Decisions** in those sections become `decisions:` entries. An answer already written there
   becomes an answer message from Eli, marked `imported: true`, `signed: false`, quoting the
   written answer.
3. `burrow migrate` writes the files. Eli reviews the result in a PR.
4. **The two files become generated views.** `burrow views` regenerates them with a header naming
   them generated from `channel/`, plus a hash of the content. `burrow check` (and a test) flags a
   hand edit by the hash. The originals stay in git history. From then on, reviews and reports are
   posted with `burrow post`.

## h. GitHub: read-only

- **Read:** PR state, reviews (who, state, commit), head commit, merged or closed. Repository
  settings and rulesets are also read where the API allows, so the UI can show whether branch
  protection is actually on.
- **How:** HTTPS `GET`s to `api.github.com`, **unauthenticated by default**. The repository is
  public, and an unauthenticated read of PR #6's reviews worked on 2026-11-29, with a limit of 60
  requests an hour. Responses are cached for a minute.
  - An optional **read-only** fine-grained token (via an environment variable) raises the rate
    limit or allows a private repository.
  - Burrow never uses `gh`, so it never holds the user's write-capable token.
- **No write calls exist in the code.** A test checks that the GitHub client only issues `GET`.
- **"The engineer"** is configured in `burrow.toml` (`engineer_github: eliw256`). Only an approving
  review by that login at the current head commit counts as Approved.
- **No builder identity yet [amendment 1].** GitHub doesn't let a PR's author approve it, and as
  of 2026-11-30 the builder opens PRs as eliw256. So no PR can reach Approved, and the gate
  display can't work until the builder has its own machine account.
  - Burrow detects this: the PR's author is the engineer's account.
  - It says so plainly on the proposal page and in the inbox: "PRs are authored by the engineer's
    account: approvals impossible."
  - It never shows such a PR as approved or approvable.

## i. Extension point: Puffin plugs in

`burrow.toml` names extensions as `module:object`, for example `puffin.burrow_ext:extension`. An
extension is plain data and functions, no UI code:
- **`library_sources(root) -> Iterable[Item]`:** Puffin adds `TPL-`, `PRT-`, citation and extract
  items, the same code `puffin/evidence` has today.
- **`proposal_panels(proposal_dir) -> list[Block]`:** typed blocks the kernel UI knows how to
  draw, such as Puffin's op summary, schematic diff, lint findings and render. Blocks are
  Markdown, a diff, an image path inside the repository, or a table.
- **`proposal_status(proposal_dir) -> str | None`:** Puffin reports write-back unconfirmed,
  confirmed or restored, from its checkpoint.
- **`brief_reading_order() -> list[str]`:** Puffin adds PUFFIN_SPEC.md and the current milestone
  note.

There is no extension JavaScript in v0. The kernel draws every block, which keeps the security
model simple. Burrow loads only the extensions named in its own configuration file.

**The dependency rule test:** an AST scan of `burrow/` fails on any `import puffin` or
`from puffin`. A second test checks Burrow works with no extensions configured.

## j. Security and threat model

**Server:** the same model as Puffin's UI:
- 127.0.0.1 only;
- a per-session token in the URL fragment, sent as a bearer header;
- Host and Origin checks, no CORS, a strict CSP;
- no network access except the read-only GitHub `GET`s.

**An agent on the same machine,** running as Eli's macOS user, has these capabilities:

| It could | Mitigation |
|---|---|
| Write a file claiming `from: eli` (an answer that seems to authorize a run) | Every Eli record is labeled unsigned. Answers authorize only a run's non-gated scope (PROTOCOL.md v0.2 §8). Anything gated needs the GitHub approval, which Burrow reads and never writes. The UI also shows each record's git provenance (committed by whom, or uncommitted). |
| Read the UI's token, for example from the terminal that started `burrow ui`, and post through the API as Eli | The same as above: what it can produce is an unsigned answer, never an approval |
| Delete or rewrite records | Git history. Records are never edited in place, so an edit shows as a diff. |
| Edit Burrow's own code to change what counts as Approved | Only CI on a protected branch, or Eli's review of the PR, catches this. The same limit as the gate note (docs/PROTOCOL_IMPLEMENTATION.md §d). |
| Approve a PR as Eli | **Only if it holds Eli's GitHub credentials.** That is the open builder-identity decision in REVIEW.md, and the fix is a separate machine account; a token on Eli's account still acts as Eli. Until then, no PR can be approved at all (§h, amendment 1), and the UI says so. |
| Post as another agent (`--as reviewer`) | Shown, not prevented: the git provenance next to `from:` and the mismatch flag (§d, amendment 3) |

Through Burrow itself, an agent **can't** approve, sign, verify, confirm or restore anything. No
such path exists, and a test enumerates the surface. It also can't write to GitHub, because the
client only issues `GET` and Burrow holds no token by default.

## k. Build order, after this note and the prototype are approved

Each stage is one or more runs, with tests, the full suite green and a PR:
1. **Kernel package and formats:** records, exclusive create, the IDs, the index with the Library
   moved in, and the dependency test. About 1–2 runs.
2. **Service, CLI and MCP:** inbox, channel, post, answer (UI-only), proposals, runs, brief,
   GitHub read. About 2 runs.
3. **UI:** inbox, channel, proposals, runs and Library, from the approved prototype. About 2–3
   runs.
4. **Migration and generated views,** with Eli reviewing the migration PR. About 1 run.
5. **The Puffin extension:** Library sources, proposal panels and write-back status. About 1 run.

**Acceptance,** as in the brief:
- Eli's inbox shows the open decisions and the approval state of open PRs.
- An answer Eli types appears as an unsigned Eli message.
- `brief --as builder` lists exactly the authorized items.
- A review and a report posted through the CLI or MCP show in the UI with no hand-edited Markdown.
- Two concurrent writers don't overwrite each other (a test with parallel processes).
- The migrated history is browsable.

## Decisions (answered 2026-11-30)

Answered in docs/REVIEW.md, "Review of the dev platform design note" (interim, quoting Eli,
2026-11-29: "Approve all. I like the name Burrow."), each per the recommendation:
- **P1:** the name is Burrow.
- **P2:** (a), a `burrow/` package in this repository that never imports `puffin`.
- **P3:** (a), Svelte 5 + Vite with shared design tokens.
- **P4:** (a), runs as `runs/RUN-…` records with reports as messages. It needs the PROTOCOL.md §5
  change, which lands in a gated PR.
- **P5:** (a), unsigned answers authorize non-gated scope only.
- **P6:** (a), unauthenticated GitHub reads, with an optional read-only token.
- **P7:** (a), build after M5 Run A.
- **P8:** (a), generated views during the transition, then retire them.

The options as first written:

- **P1. Name.** *Recommendation:* pick a short name now, since it becomes the package and command.
  "Burrow" is a placeholder.
- **P2. Where the code lives.** (a) A `burrow/` package in this repository, never importing
  Puffin; (b) a new repository now. *Recommendation: (a)*, extracted once the formats settle.
- **P3. UI stack.** (a) Svelte 5 + Vite, like Puffin, sharing design tokens moved into Burrow;
  (b) server-rendered HTML with no build step. *Recommendation: (a)*, for one stack, the
  prototype rules and the dithering reused.
- **P4. Runs as records.** (a) `runs/RUN-…` files, with reports as messages, so `RUN-` names the
  run; (b) runs as `kind: work-order` messages, with `RUN-` kept for reports as in PROTOCOL.md §5.
  *Recommendation: (a)*. It needs a one-line protocol change to §5.
- **P5. What an unsigned UI answer may authorize.** (a) Non-gated run scope only, matching v0.2
  §8, while gated steps still need the PR approval; (b) nothing, so every authorization goes
  through a PR. *Recommendation: (a)*. (b) would put a PR in front of every instruction.
- **P6. GitHub access.** (a) Unauthenticated reads (public repository), with an optional
  read-only token; (b) always a read-only token. *Recommendation: (a)*.
- **P7. Order.** (a) Build after M5 Run A, as the reviewer proposes, so the remaining M5 runs use
  Burrow; (b) build now, before M5; (c) after M5. *Recommendation: (a)*. This note and the
  prototype can happen while Run A runs.
- **P8. Generated REVIEW.md and RUN_REPORT.md.** (a) Keep them as generated views, checked by
  hash; (b) retire them after migration and point readers to `burrow channel`. *Recommendation:
  (a)* during the transition, then (b).
