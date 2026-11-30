---
id: BRD-2026-11-29-dev-platform
title: Dev platform brief (prompt for the builder)
author: Claude (reviewer), for Eli
date: 2026-11-29
status: proposed; actionable only once Eli approves it (PROTOCOL.md §8)
---

# Dev platform: a workspace built on the protocol

## Why

Today the protocol runs on two hand-edited Markdown files (REVIEW.md, RUN_REPORT.md) and on Eli
relaying "go read the review" between chat sessions. That has already cost us: instructions lost in
a relay, and a review overwritten twice by an editor holding an old copy. Eli wants one place where
he and the agents work, built on PROTOCOL.md, that is pleasant for a human and easy for an agent.

This is protocol stages 3 (channel) and 4 (persistent proposals), plus an interface. It is also
the protocol's second application, which is the point where PROTOCOL.md §15 says the kernel becomes
its own engine.

## The ask

Build a small local dev platform: a web UI for Eli, and a CLI and MCP server for agents, over the
same files and the same API (Principle 2: same tools, different authority).

### What it shows and does (v0)

1. **Inbox (home screen).** Everything that needs the current party: messages that @mention them,
   and for Eli, decisions waiting for his answer and items waiting for his approval. Each with one
   line of context and a link.
2. **Channel.** One open log with IDs (`MSG-YYYY-MM-DD-slug`, D1). @mentions alert only the
   mentioned party; everything else is a public receipt. Filter by party, by linked item, by text.
   Messages are self-contained; a message can link Library items, proposals and commits.
3. **Proposals.** A board by state (PROTOCOL.md §7: Draft, Proposed, Approved, Applied, Write-back
   unconfirmed, Confirmed/Restored, Rejected, Stale, Withdrawn). A proposal page shows the summary,
   the diffs, the evidence (Library IDs, rendered), verification results, and its decisions, each
   with an answer field for Eli.
4. **Runs.** A run is a scoped work order: written scope, stop conditions, approval status, and the
   run report when done. Starting a run produces an agent brief (below).
5. **Library.** Browse and search, reusing Puffin's Library (stages 1-2) rather than rewriting it.
6. **Agent brief.** `<tool> brief --as builder` (and an MCP tool) prints exactly what the agent may
   act on: approved runs and instructions, open questions, and the reading order. It replaces
   "read CLAUDE.md, then the newest section of REVIEW.md". Unapproved items are listed as open,
   never as actionable.

### Rules it must follow

- **Truth stays in the repository as files** (`channel/`, `library/`, `proposals/` at the root,
  D2), one file per message or record, so concurrent writers never overwrite each other. The UI
  and CLI are views and editors over those files. Git is the history.
- **REVIEW.md and RUN_REPORT.md become generated views** of the channel. Migrate their existing
  sections into messages once, keeping the originals in git history.
- **Approvals.** The interim gate is GitHub PR approval (docs/GITHUB_GATE.md). The platform reads
  approval state from GitHub (read-only) and shows it; it never approves anything itself. Decisions
  Eli types into the UI are recorded as Eli-authored messages labeled **unsigned (interim)**,
  because until the passkey gate exists, a local UI can't prove who typed. The UI must make that
  label visible, and gated steps must still require the PR approval.
- **Agents can't do what the protocol forbids** (PROTOCOL.md §12): no API, CLI command or MCP tool
  for approving, signing, verifying templates or parts, or confirming write-back.
- **Security:** the same model as Puffin's UI (127.0.0.1 only, per-session token in the URL
  fragment, Host and Origin checks, no CORS). No network access except read-only GitHub API calls.
- **Generic.** The kernel must not import Puffin. Puffin-specific views (e.g. rendering a schematic
  diff) plug in through a small extension point. A test enforces the dependency direction.

### Scope limits for v0

- No passkey gate (that's stages 5-6), no phone app, no real-time push beyond the local UI
  refreshing when files change, no multi-machine sync beyond git.
- Not a chat client for the AI. Agents keep running in Claude Code and chat; the platform is where
  their work lands and where Eli decides.

## How to build it (the usual way)

1. **Design note first, then STOP** (`docs/DEV_PLATFORM.md`): where the code lives (a package in
   this repo with no Puffin imports, or a new repository; recommend one), file formats for
   messages, proposals and runs (front matter fields), the API, the migration plan for
   REVIEW.md/RUN_REPORT.md, the agent brief format, the GitHub read-only integration, the
   extension point for Puffin views, the threat model (what an agent on the same machine could and
   couldn't do through the platform), and "Decisions for Eli" with recommendations.
2. **Static prototype of the Inbox, Channel and Proposal page, then STOP** for Eli's review of the
   look. Reuse Puffin's palette, fonts and dithering rules.
3. **Then build:** file formats and API with tests; CLI and MCP; the UI; the migration; the agent
   brief; GitHub read-only status.

## Acceptance

- Eli opens the platform, sees in his Inbox the open decisions from the latest review and the
  approval state of open PRs, answers a decision, and that answer appears in the channel as an
  Eli-authored, unsigned message.
- A builder agent runs `brief --as builder` and gets exactly the approved, actionable items, with
  nothing unapproved presented as actionable.
- The reviewer posts a review and the builder posts a run report through the CLI or MCP, both
  visible in the UI, with no hand-edited Markdown and no relaying by Eli.
- Two agents writing messages at the same time don't overwrite each other.
- REVIEW.md and RUN_REPORT.md history is browsable as messages.
