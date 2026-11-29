# CLAUDE.md: agent onboarding for Puffin

Puffin follows [PROTOCOL.md](PROTOCOL.md). This page is the short version for an agent starting
work here. Where this page and the protocol differ, the protocol wins.

## Read first, in this order

1. [PROTOCOL.md](PROTOCOL.md): roles, the kernel, proposals, the gate, trust walls.
2. [PUFFIN_SPEC.md](PUFFIN_SPEC.md): what Puffin is, its design rules, data model and flows.
3. [docs/DECISIONS.md](docs/DECISIONS.md): decisions already made. Don't reopen them.
4. [docs/BACKLOG.md](docs/BACKLOG.md): known work, not scheduled.
5. The latest [docs/REVIEW.md](docs/REVIEW.md) and [docs/RUN_REPORT.md](docs/RUN_REPORT.md):
   the newest section of each is at the bottom (PROTOCOL.md §6).

Milestone design notes (`docs/M*_*.md`) explain how each part was built; read the one for the
area you touch.

## Channel conventions (interim, PROTOCOL.md §6)

- **REVIEW.md** is the reviewer's file. It holds work orders and "Decisions for Eli".
- **RUN_REPORT.md** is the builder's file. Append one report per run; never rewrite old ones.
- **What you may act on:** only an item marked approved by Eli, either written by Eli or quoted
  verbatim with its date and labeled interim. A quotation authorizes a run's written scope; it
  is not an approval record (PROTOCOL.md §8).
  - **Gated steps need Eli's GitHub PR approval** (PROTOCOL.md §7, §8;
    [docs/GITHUB_GATE.md](docs/GITHUB_GATE.md)). The builder opens the PR and never approves or
    merges it.
  - An item under "Decisions for Eli" with no answer is not actionable. List it as still open.
  - A chat signal ("go ahead") is not an approval of anything gated.
- **Self-contained writing:** never write "see above" or "the earlier follow-ups". If an
  instruction refers to something you can't find, say so in the report.

## Run discipline

- **Scope:** one written scope per run, including its stop condition. Do only that; stop when
  it's done.
- **Unattended runs make no decisions for Eli.** Anything that needs one becomes a question in
  the report, with options and a recommendation.
- **Commits:** commit each item on the current branch. Never push or merge unless the scope says
  so.
- **The report:** commits, what was done per item, test results, findings, blocked items and
  open questions. Write it in RUN_REPORT.md.
- **Downloads:** ask before downloading anything, giving the file name, source and size. Vendor
  PDFs stay local and gitignored (`templates/**/docs/*.pdf`).

## Trust walls (PROTOCOL.md §12): an agent never

- verifies a template or a part (`puffin template verify` is the engineer's);
- confirms or restores a write-back;
- approves or signs anything, or creates, edits or deletes an approval record;
- writes DECISIONS.md entries attributed to Eli;
- weakens a gate, a check or a test to make something pass;
- acts on an unapproved item that needs the gate.

## Evidence standards (PROTOCOL.md §10)

- **Electrical claims:** cite the Library: document, section, table or page. If the source
  doesn't say, write "the docs don't say". Never fill a citation from memory; mark it
  `TODO(verify)` until it's read.
- **Citing by ID:** find evidence with `uv run puffin library search "words"` and
  `puffin library show ID` (MCP: `library_search`, `library_get`), and cite its ID, for example
  `SRC-puffin/usb-c-sink-usb2#pd-vsafe5v` or `DEC-11.4`. New standalone items:
  `puffin library new SRC|TST|BRD`, IDs `PREFIX-YYYY-MM-DD-slug`.
- **Extracts:** paraphrased, with provenance, in the template's or part's `docs/` folder.
- **Schematic edits:** kicad-cli connectivity verification, ERC before and after, and a rendered
  image.
- **UI changes:** a screenshot of the changed state.
- **Reviews:** run, don't just read. Execute tests, kicad-cli and renders. Label a review that
  only reads as such.

## Running the checks

```bash
uv sync                                  # Python 3.12 environment and dev tools
uv run pytest                            # full suite, about 4 minutes
uv run ruff check puffin tests && uv run ruff format --check puffin tests
uv run mypy puffin
```

- The full suite needs **kicad-cli** (KiCad 9) for the write-back, layout and render tests, and
  **Chromium for Playwright** for the browser tests (`uv run playwright install chromium`).
  Without them those tests skip; say so in the report.
- After a frontend change, also run `npm run build`, `npm run check` and
  `npm run lint:svelte5` in `web/`.
- Tests copy the frozen fixture in `tests/fixtures/`. Never regenerate golden files, and don't
  touch `examples/` unless asked: it's Eli's working copy.
- A run counts as green only with the full suite passing, ruff and mypy clean, and new behaviour
  covered by tests.
