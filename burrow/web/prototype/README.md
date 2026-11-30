# Burrow: static prototype (Inbox, Channel, Proposal page)

Step 2 of docs/DEV_PLATFORM_BRIEF.md. It's a look review: sample data in `data.js`, shaped like
the records in docs/DEV_PLATFORM.md §c and filled with this repository's real state on
2026-11-30. Nothing is read from disk or saved. Eli's review of it is the visual spec for the
real UI, which is built with Svelte 5 + Vite (decision P3).

Open it from the repository root:

```bash
python3 -m http.server 5200 --bind 127.0.0.1 --directory burrow/web/prototype
```

Then visit http://127.0.0.1:5200/. The views are `#inbox` (home), `#channel` and `#proposal`.

- **No build step and no npm install:** plain HTML, CSS and JS, so no new packages were
  downloaded. The Svelte build comes with the real UI.
- **Look:** Puffin's palette and type (PUFFIN_SPEC.md §7, web/src/lib/theme.css).
  - Red and orange are semantic only (errors, warnings), and always come with a glyph and an
    outline.
  - Text never sits on a dither.
  - Diffs are tinted blue and bone.
- **Party marks:** ordered dithers drawn on whole device pixels, the same rules as Puffin's
  `DitherCanvas`, using only the cool colours.
- **Fonts:** Inter and JetBrains Mono (latin 400/600) are copied from @fontsource under the SIL
  Open Font License 1.1; the license texts are in `fonts/`.
- **The schematic image** is `docs/previews/usb-c-sink-stored-layout.png`.
