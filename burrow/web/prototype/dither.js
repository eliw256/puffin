// Ordered-dither marks, drawn as Puffin's DitherCanvas does (web/src/lib/DitherCanvas.svelte):
// every cell is a whole number of device pixels and the canvas is never resampled, so there is no
// moiré at any zoom or density. Colours and 4x4 masks come from web/src/lib/dither.json.
// Party marks use only the cool colours (red and orange stay semantic: error and warning).
(function () {
  const COLORS = { dark: "#282226", blue: "#31447C", cream: "#F5DBA0", bone: "#D8D2C8" };
  const MASKS = {
    solid: ["0000", "0000", "0000", "0000"],
    bayer50: ["1010", "0101", "1010", "0101"],
    bayer75: ["1111", "0101", "1111", "0101"],
    vlines: ["1010", "1010", "1010", "1010"],
    diag: ["1000", "0001", "0010", "0100"],
    dots: ["1000", "0000", "0000", "0000"],
  };
  // one swatch per party; same rules as the pin families, different meaning
  const PARTY = {
    eli: { a: "cream", b: null, pattern: "solid" },
    reviewer: { a: "dark", b: "bone", pattern: "diag" },
    builder: { a: "blue", b: "bone", pattern: "bayer50" },
    system: { a: "dark", b: "bone", pattern: "dots" },
  };

  function draw(canvas, swatch, cssSize, cell) {
    const dpr = window.devicePixelRatio || 1;
    const px = Math.round(cssSize * dpr);
    const step = Math.max(1, Math.round(cell * dpr));
    canvas.width = px;
    canvas.height = px;
    canvas.style.width = px / dpr + "px";
    canvas.style.height = px / dpr + "px";
    const ctx = canvas.getContext("2d");
    for (let y = 0; y * step < px; y++) {
      for (let x = 0; x * step < px; x++) {
        const useB = swatch.b && MASKS[swatch.pattern][y & 3][x & 3] === "1";
        ctx.fillStyle = COLORS[useB ? swatch.b : swatch.a];
        ctx.fillRect(x * step, y * step, step, step);
      }
    }
  }

  window.partyMark = function (party, size) {
    const canvas = document.createElement("canvas");
    canvas.className = "mark";
    canvas.setAttribute("aria-hidden", "true");
    canvas.dataset.party = party;
    canvas.dataset.size = String(size || 14);
    draw(canvas, PARTY[party] || PARTY.system, size || 14, 2);
    return canvas;
  };

  window.redrawMarks = function () {
    document.querySelectorAll("canvas.mark").forEach((c) => {
      draw(c, PARTY[c.dataset.party] || PARTY.system, Number(c.dataset.size), 2);
    });
  };
  matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`).addEventListener("change", () =>
    window.redrawMarks(),
  );
})();
