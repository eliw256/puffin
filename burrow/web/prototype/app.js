// Burrow static prototype: Inbox, Channel and a Proposal page (docs/DEV_PLATFORM.md §e).
// Plain DOM, no build step; the real UI is Svelte 5 (decision P3). Sample data in data.js.
(function () {
  const B = window.BURROW;
  const $ = (html) => {
    const t = document.createElement("template");
    t.innerHTML = html.trim();
    return t.content;
  };
  const party = (p) => `<span class="party" data-mark="${p}">${B.parties[p] ? B.parties[p].name : p}</span>`;
  const chip = (text, cls = "") => `<span class="chip ${cls}">${text}</span>`;
  const idchip = (id) => `<a class="chip" href="#record:${id}">${id}</a>`;
  const when = (iso) => iso.replace("T", " ").replace("Z", " UTC");
  const noBuilder = !B.repo.builderIdentity;

  function marks(root) {
    root.querySelectorAll("[data-mark]").forEach((el) => {
      if (!el.querySelector("canvas")) el.prepend(window.partyMark(el.dataset.mark, 14));
    });
  }

  const identityBanner = () => noBuilder ? `
    <div class="banner" role="status"><span class="glyph">▲</span><div>
      <b>PRs are authored by the engineer's account: approvals impossible.</b>
      The builder opens PRs as <code>${B.repo.engineer}</code>, and GitHub doesn't let a PR's author approve it.
      Until the builder has its own machine account, nothing can reach <i>Approved</i>, and git provenance
      can't tell the parties apart. <a href="#record:MSG-2026-11-29-reviewer-review-of-runs-5-and-6#d1">Decide the builder identity</a>.
    </div></div>` : "";

  // --- inbox --------------------------------------------------------------------------------
  function inbox() {
    const open = [];
    B.messages.forEach((m) => (m.decisions || []).forEach((d) => { if (!d.answer) open.push({ m, d }); }));
    const mentions = B.messages.filter((m) => m.to.includes(B.me) && m.from !== B.me);
    const prs = B.prs.filter((p) => p.state === "open");
    document.getElementById("count-inbox").textContent = open.length + prs.length + mentions.length;
    return `
      <header class="page"><div><h1>Inbox</h1><p>What needs you. ${open.length} decisions, ${prs.length} PRs, ${mentions.length} mentions.</p></div></header>
      ${identityBanner()}
      <div class="section-title"><h2>Decisions waiting for your answer</h2><span class="muted">${open.length}</span></div>
      <div class="list">${open.map(({ m, d }) => `
        <div class="row"><span data-mark="${m.from}"></span><div>
          <div class="title"><a href="#record:${m.id}#${d.id}">${d.q}</a></div>
          <div class="context">Recommendation: ${d.rec}</div>
          <div class="meta">${party(m.from)} <span class="id">${m.id}#${d.id}</span></div>
        </div><div class="right">${when(m.date)}<br><a class="btn" href="#record:${m.id}#${d.id}">Answer</a></div></div>`).join("")}</div>

      <div class="section-title"><h2>Pull requests waiting for your review</h2><span class="muted">GitHub, read-only · cached 1 min</span></div>
      <div class="list">${prs.map((p) => `
        <div class="row"><span class="mono muted">#${p.number}</span><div>
          <div class="title">${p.title}</div>
          <div class="meta">${p.gated ? chip("gated", "blue") : chip("not gated")}
            ${chip("author " + p.author, p.author === B.repo.engineer ? "warn" : "")}
            ${chip("no approving review")} <span class="id">head ${p.head}</span>
            ${p.link ? idchip(p.link) : ""}</div>
          ${p.author === B.repo.engineer ? `<div class="fine">Authored by your account, so GitHub won't let you approve it. Merging is the only way to accept it until the builder identity exists.</div>` : ""}
        </div><div class="right"><a href="#pr-${p.number}">open on GitHub ↗</a></div></div>`).join("")}</div>

      <div class="section-title"><h2>Mentions of you</h2><span class="muted">${mentions.length}</span></div>
      <div class="list">${mentions.map((m) => `
        <div class="row"><span data-mark="${m.from}"></span><div>
          <div class="title"><a href="#record:${m.id}">${m.id}</a> ${chip(m.kind)}</div>
          <div class="context">${m.body.replace(/<[^>]+>/g, "").slice(0, 150)}…</div>
          <div class="meta">${party(m.from)}${provenance(m)}</div>
        </div><div class="right">${when(m.date)}</div></div>`).join("")}</div>`;
  }

  function provenance(m) {
    if (m.commit === "uncommitted") return `<span class="prov">uncommitted</span>`;
    const mismatch = noBuilder && m.from !== "eli";
    return `<span class="prov ${mismatch ? "mismatch" : ""}" title="${mismatch ? "committed by the engineer's account, not by " + m.from : ""}">committed by ${m.commit}</span>`;
  }

  // --- channel -------------------------------------------------------------------------------
  function channel() {
    const msgs = [...B.messages].sort((a, b) => a.date.localeCompare(b.date)); // newest last
    return `
      <header class="page"><div><h1>Channel</h1><p>One open log. @mentions alert; everything else is a receipt.</p></div></header>
      ${identityBanner()}
      <div class="filters" role="search">
        <input type="search" placeholder="Filter by text, ID or linked item (e.g. RUN-2026-11-30…)" aria-label="Filter">
        <select aria-label="Party"><option>Everyone</option><option>eli</option><option>reviewer</option><option>builder</option></select>
        <select aria-label="Kind"><option>All kinds</option><option>review</option><option>report</option><option>work-order</option><option>answer</option><option>message</option></select>
        <label class="muted"><input type="checkbox"> only mentions of me</label>
      </div>
      ${msgs.map(message).join("")}
      <div class="panel"><h2>Post as Eli</h2>
        <div class="answer"><textarea placeholder="Write a message. @reviewer or @builder to alert them; link IDs like RUN-… or PRP-…"></textarea></div>
        <div style="display:flex;gap:8px;align-items:center;margin-top:8px"><button class="btn primary" disabled>Post (prototype)</button>
        <span class="unsigned">unsigned (interim)</span><span class="fine">Answers authorize non-gated scope only; gated steps still need your PR approval.</span></div>
      </div>`;
  }

  function message(m) {
    const receipt = m.to.length === 0;
    const toMe = m.to.includes(B.me);
    return `
      <article class="msg ${receipt ? "receipt" : ""} ${toMe ? "mentions-you" : ""}" id="${m.id}">
        <header>${party(m.from)} <span class="kind">${m.kind}${receipt ? " · receipt" : ""}</span>
          ${m.from === "eli" ? `<span class="unsigned">unsigned (interim)</span>` : ""}
          ${m.imported ? chip("imported from REVIEW.md") : ""}
          <span class="id">${m.id}</span> ${provenance(m)}
          <span class="when">${when(m.date)}</span></header>
        <div class="body">${m.body}</div>
        ${(m.decisions || []).map((d) => `
          <div class="decision" id="${m.id}#${d.id}"><div class="q">${d.q} <span class="id">#${d.id}</span></div>
            <div class="rec">Options: ${d.options.join(" · ")}. Recommendation: ${d.rec}</div>
            ${d.answer ? `<div class="answered">Answered: ${d.answer}</div>` : `<div class="fine">Open: no answer yet. <a href="#record:${m.id}#${d.id}">Answer</a></div>`}
          </div>`).join("")}
        ${(m.re || []).length || (m.aliases || []).length ? `<div class="links">${(m.re || []).map(idchip).join("")}${(m.aliases || []).map((a) => chip("alias " + a)).join("")}</div>` : ""}
      </article>`;
  }

  // --- proposal page --------------------------------------------------------------------------
  const STATES = ["Draft", "Proposed", "Approved", "Applied", "Write-back unconfirmed"];
  const TERMINAL = ["Confirmed", "Restored", "Rejected", "Stale", "Withdrawn"];

  function proposal() {
    const p = B.proposals[0];
    const counts = (s) => B.proposals.filter((x) => x.state === s);
    return `
      <header class="page"><div><h1>Proposals</h1><p>By state (PROTOCOL.md §7). Burrow never writes <i>Approved</i>: it reads it from GitHub.</p></div></header>
      ${identityBanner()}
      <div class="board">${STATES.map((s) => `
        <div class="col"><h3>${s}<span>${counts(s).length}</span></h3>
          ${counts(s).map((x) => `<a class="card ${x === p ? "current" : ""}" href="#proposal">${x.title}<span class="id">${x.id}</span></a>`).join("") || `<div class="muted fine">${s === "Approved" && noBuilder ? "Can't be reached until the builder identity exists" : "none"}</div>`}
        </div>`).join("")}</div>
      <div class="terminal">Closed: ${TERMINAL.map((s) => `${s} ${counts(s).length}`).join(" · ")}</div>

      <div class="layout2" style="margin-top:18px">
        <div>
          <div class="panel">
            <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">${chip("Proposed", "state blue")}
              <span class="id">${p.id}</span> ${party(p.from)} <span class="prov mismatch">committed by eliw256 · 7e19c2a</span></div>
            <h1 style="font-size:18px;margin:10px 0 6px">${p.title}</h1>
            <p style="color:var(--bone);margin:0">Places the verified template <code>puffin/usb-c-sink-usb2</code> v1 on U1 as instance USB, with write-back into
              <code>hw/robot/robot.kicad_sch</code> from the stored layout. Binds D+/D− to GPIO20/19 (USB Serial/JTAG), VBUS to the VBUS net, VDD to +3V3.</p>
            <div class="links" style="margin-top:10px">${idchip("TPL-puffin/usb-c-sink-usb2")} ${idchip("RUN-2026-11-30-m5-run-a-mcp-tools")} ${chip("verified by Eli, 2026-11-29", "ok")}</div>
          </div>

          <div class="panel"><h2>Changes</h2>
            <div class="tabs" role="tablist"><button class="on">puffin.yaml</button><button>Schematic</button><button>Firmware headers</button><button>BOM</button></div>
            <pre class="diff"><span class="hunk">@@ components @@</span><span class="add">+  J1:  {part: gct/usb4105-gf-a, board: main, value: USB4105-GF-A}</span><span class="add">+  U4:  {part: st/usblc6-2sc6, board: main, value: USBLC6-2SC6}</span><span class="add">+  D1:  {part: ti/esd441-dpy, board: main, value: ESD441DPYR}</span><span class="add">+  R4:  {part: generic/resistor, value: 5.1k, params: {tolerance: 1%}}</span><span>   …</span><span class="hunk">@@ nets @@</span><span class="del">-  VBUS: []</span><span class="add">+  VBUS: [J1.VBUS, U4.VBUS, C7.1, D1.IO]</span><span class="add">+  USB_DP: [R6.2, C5.1, R8.1, U1.GPIO20]</span></pre>
          </div>

          <div class="panel"><h2>Schematic preview <span class="muted" style="text-transform:none;letter-spacing:0">Puffin extension · rendered by kicad-cli</span></h2>
            <img class="render" src="usb-c-block.png" alt="The USB-C block as it will be written into the schematic">
            <ul class="checks" style="margin-top:10px">
              <li><span class="pass">✓</span> kicad-cli: netlist equals the graph (all pads, managed or not)</li>
              <li><span class="pass">✓</span> ERC: no new violations</li>
              <li><span class="warn">▲</span> lint: 7 warnings (text on wire ×6, decoupling distance ×1), 0 errors</li>
              <li><span class="pass">✓</span> full test suite: passed (sample)</li>
            </ul>
          </div>

          <div class="panel"><h2>Evidence</h2>
            <div class="evidence"><a class="chip" href="#record:SRC-puffin/usb-c-sink-usb2#pd-vsafe5v">SRC-puffin/usb-c-sink-usb2#pd-vsafe5v</a>
              <div style="margin-top:6px">vSafe5V: 4.75 V min, 5.5 V max.</div>
              <div class="src">USB Power Delivery Specification R3.3 V1.0, §4.7.3 Table 4.9, p. 89 · read</div></div>
            <div class="evidence"><a class="chip" href="#record:PRT-ti/esd441-dpy">PRT-ti/esd441-dpy</a>
              <div style="margin-top:6px">IO stand-off 5.5 V (meets vSafe5V max); breakdown 6 V min; 8.6 V clamp at 6 A 8/20 µs.</div>
              <div class="src">TI SLVSH26C Rev. C, §5.6, p. 6 · read</div></div>
          </div>
        </div>

        <aside>
          <div class="panel"><h2>Approval</h2>
            <dl class="gh"><dt>Gate</dt><dd>GitHub PR approval (interim)</dd>
              <dt>PR</dt><dd>#9 · open · head 7e19c2a</dd>
              <dt>Author</dt><dd><span class="chip warn">eliw256 (the engineer)</span></dd>
              <dt>Reviews</dt><dd>none</dd>
              <dt>State</dt><dd>Proposed: <b>approval impossible</b> while you author the PR</dd></dl>
            <div class="fine">Burrow reads this from GitHub and never approves. There is no approve button here, by design.</div>
          </div>

          <div class="panel"><h2>Decisions</h2>
            <div class="decision"><div class="q">Write the block into the schematic now, or Puffin only?</div>
              <div class="rec">Recommendation: Puffin + schematic. It's verified by kicad-cli and you can restore it.</div>
              <div class="answer"><div class="opts"><button class="btn">Puffin + schematic</button><button class="btn">Puffin only</button></div>
                <textarea placeholder="Optional note"></textarea>
                <div style="display:flex;gap:8px;align-items:center;margin-top:8px"><button class="btn primary" disabled>Record answer (prototype)</button><span class="unsigned">unsigned (interim)</span></div>
                <div class="fine">Recorded as your message, unsigned. It authorizes non-gated scope only. This proposal is gated: it still needs the PR approval.</div></div>
            </div>
          </div>

          <div class="panel"><h2>History</h2>
            <ul class="checks"><li><span class="mono muted">22:41</span> builder created (Draft)</li>
              <li><span class="mono muted">22:44</span> builder proposed</li>
              <li><span class="mono muted">22:45</span> PR #9 opened (GitHub)</li></ul>
            <div class="fine">Each step is an event file in <code>proposals/${p.id}/events/</code>, never edited.</div>
          </div>
        </aside>
      </div>`;
  }

  function placeholder(name) {
    return `<header class="page"><div><h1>${name}</h1><p>Not part of this prototype: Inbox, Channel and the Proposal page are.</p></div></header>`;
  }

  function route() {
    const hash = location.hash.slice(1) || "inbox";
    const view = hash.startsWith("record:") ? "channel" : hash.split("-")[0];
    const pages = { inbox, channel, proposal, runs: () => placeholder("Runs"), library: () => placeholder("Library") };
    const main = document.getElementById("view");
    main.replaceChildren($((pages[view] || inbox)()));
    document.querySelectorAll("nav.side a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
    marks(main);
    if (hash.startsWith("record:")) {
      const target = document.getElementById(hash.slice("record:".length));
      if (target) target.scrollIntoView({ block: "start" });
    } else main.scrollTop = 0;
  }

  document.getElementById("brand-mark").append(window.partyMark("system", 20));
  const who = document.getElementById("who");
  who.innerHTML = party("eli") + ` <span class="muted">engineer</span>`;
  marks(who);
  inbox(); // fills the inbox count
  window.addEventListener("hashchange", route);
  route();
})();
