# The GitHub PR gate (interim approvals, D3 option G3)

Status: interim mechanism under PROTOCOL.md v0.2 §8, until passkey signing (G2) exists. Written
2026-11-29 for instruction 4 of the run-4 review. This note describes a workflow and the settings
it needs. **Agents never change repository settings; Eli makes every change listed under
"Settings Eli makes".**

## What needs the gate

Per PROTOCOL.md §7 (decision D5, option c), these need Eli's PR approval:
- template and part verification;
- write-back confirm and restore;
- decision-log entries;
- protocol changes;
- every agent-authored proposal.

Eli's own direct edits don't.

## A gated PR

- **One PR per gated change,** opened by the builder from its own branch into `main`.
- **The description stands alone** (PROTOCOL.md §7):
  - a summary another engineer could follow;
  - the exact change (GitHub shows the diff);
  - the rationale, with Library IDs as evidence;
  - verification results (tests, kicad-cli, ERC, renders);
  - risks;
  - any decisions needed, phrased as questions with options.
- **Labeled `gated`** (Eli creates the label), with the kind in the title, for example
  `[gated: template] puffin/usb-c-sink-usb2 v2`.
- **The approval binds to content.** If a new commit is pushed after Eli approves, the approval
  is dismissed (see the settings) and Eli approves again.

## What the builder does

- Opens the PR, keeps it up to date, and answers review comments with commits.
- Never approves, merges, closes or reopens a gated PR on Eli's behalf.
- Never dismisses a review, pushes to `main`, or changes branch protection, rulesets, labels,
  CODEOWNERS or any repository setting.
- Never treats a chat message, a REVIEW.md quotation or a comment as the approval. Only Eli's
  GitHub approval on the PR counts.

## What Eli does

1. Reads the PR, in the browser or the GitHub mobile app.
2. **Approve** means approved. **Request changes**, or closing with a comment, means rejected,
   with a reason.
3. Merges, or lets the builder merge only if a later decision allows that. Until then, merging
   is Eli's.

## Settings Eli makes (agents must not)

1. **Give the builder its own GitHub identity.** As of 2026-11-29, the builder's `gh` and
   `git push` run as Eli's own account (eliw256). An agent holding Eli's token could approve or
   merge as Eli, so the gate means nothing until the builder uses a separate account or token.
   - **Option A:** a separate machine-user account with write access, which opens the PRs.
   - **Option B:** a fine-grained token limited to this repository, with contents and pull
     requests write but no administration. Approval still has to come from Eli's account; a PR
     author can't approve their own PR.
2. **Protect `main`** with branch protection or a ruleset:
   - require a pull request before merging, with at least one approval;
   - require review from code owners, with a CODEOWNERS file naming Eli
     (`* @eliw256`, at minimum for `templates/`, `parts/`, `PROTOCOL.md`, `docs/DECISIONS.md`);
   - dismiss stale approvals when new commits are pushed;
   - require approval of the most recent reviewable push;
   - don't allow bypassing, administrators included, if Eli wants the rule to bind him too.
     Otherwise Eli's own merges stay possible without review.
3. **Check what your plan allows (D3 caveat).** The repository is public as of 2026-11-29
   (checked read-only by the builder). Protection rules are generally available for public
   repositories, while some need a paid plan on private ones. Confirm in Settings → Branches /
   Rulesets that the rules above actually take effect. Without enforcement, G3 is only a
   convention.
4. **Create the `gated` label.**

## Limits (what G3 does not give)

- It binds to a commit SHA, not to a content hash Puffin computes. Puffin can't verify a GitHub
  approval offline.
- Its strength is Eli's GitHub account and its 2FA. Anyone with that account can approve.
- Branch protection lives in GitHub's settings, outside the repository. Agents must not change
  it, and nothing in the repository proves it is set.

These are why G2 (passkey signing on a page agents can't write) follows after the spike
(docs/PROTOCOL_IMPLEMENTATION.md §d).
