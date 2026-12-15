"""The browser play page (HTML + JS, no external assets)."""
from __future__ import annotations

import json
from html import escape


def build_page(session) -> str:
    r = session.renderer
    board = (f'<svg id="board" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {r.lay.width:.1f} {r.lay.height:.1f}" '
             f'font-family="Helvetica, Arial, sans-serif">{r.defs()}<g id="base">{r.base()}</g>'
             f'<g id="dyn"></g><g id="ui"></g><g id="hover"></g></svg>')
    static = json.dumps(session.static(), separators=(",", ":")).replace("</", "<\\/")
    return (_PAGE.replace("%%TITLE%%", escape(session.content.name))
            .replace("%%BOARD%%", board).replace("%%STATIC%%", static))


_PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%% — play</title>
<style>
  :root { --ink:#1d1d1b; --muted:#6b6a63; --line:#d8d4c7; --bg:#f7f5ef; --warn:#b71c1c; --ok:#1b7d2e; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.4 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color:var(--ink); background:var(--bg); }
  main { display:grid; grid-template-columns:minmax(0,1fr) 380px; height:100vh; }
  #boardwrap { overflow:auto; padding:6px; }
  #board { width:100%; height:auto; max-height:calc(100vh - 12px); display:block; user-select:none; }
  aside { border-left:1px solid var(--line); background:#fff; overflow:auto; padding:0 0 16px; }
  #banner { padding:12px 14px; color:#fff; }
  #banner .big { font-size:18px; font-weight:700; }
  #banner .sub { opacity:.92; }
  section { padding:8px 14px; }
  h2 { font-size:11px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:12px 0 6px; }
  button { font:inherit; padding:5px 11px; border:1px solid #c9c4b4; background:#fff; border-radius:6px; cursor:pointer; }
  button:hover:not(:disabled) { background:#f1eee5; }
  button:disabled { opacity:.45; cursor:default; }
  button.primary { background:#263238; color:#fff; border-color:#263238; }
  button.primary:hover:not(:disabled) { background:#37474f; }
  button.on { background:#fff3c4; border-color:#e0b100; }
  .row { display:flex; gap:6px; flex-wrap:wrap; align-items:center; }
  .mono { font:12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
  .chip { display:inline-block; padding:2px 8px; border-radius:10px; background:#efece3; margin:2px 4px 2px 0; cursor:pointer; border:1px solid transparent; }
  .chip.sel { border-color:#ff6f00; background:#fff3e0; }
  .chip.dim { opacity:.45; cursor:default; }
  #msg { margin:8px 14px 0; padding:7px 10px; border-radius:6px; display:none; }
  #msg.err { display:block; background:#fdecea; color:var(--warn); border:1px solid #f5c2bd; }
  #msg.info { display:block; background:#e8f5e9; color:var(--ok); border:1px solid #c8e6c9; }
  .box { border:1px solid var(--line); border-radius:8px; padding:8px 10px; margin:6px 0; }
  .await { background:#f3e5f5; border-color:#ce93d8; }
  .odds { font-size:22px; font-weight:700; }
  table.dl td { padding:1px 8px 1px 0; vertical-align:top; }
  #log div { padding:2px 0; border-bottom:1px dotted #eee; overflow-wrap:anywhere; }
  #position { width:100%; height:80px; font:11px/1.35 ui-monospace, Menlo, monospace; border:1px solid var(--line); border-radius:6px; padding:6px; }
  #tokenbox { width:100%; font:13px ui-monospace, Menlo, monospace; padding:5px 7px; border:1px solid var(--line); border-radius:6px; }
  label.tg { display:inline-flex; gap:4px; align-items:center; margin-right:8px; cursor:pointer; }
  #dyn polygon, #dyn polyline, #dyn circle, #dyn path, #dyn text, #dyn rect, #ui *, #hover * { pointer-events:none; }
  #dyn .unit, #dyn .unit * { pointer-events:auto; }
  #ui .dest, #ui .dest * { pointer-events:auto; cursor:pointer; }
  .hint { color:var(--muted); font-size:12.5px; }
  dialog { border:1px solid var(--line); border-radius:10px; padding:16px 18px; }
  @media (max-width:950px) { main { grid-template-columns:1fr; height:auto; } aside { border-left:0; } }
</style></head>
<body>
<main>
  <div id="boardwrap">%%BOARD%%</div>
  <aside>
    <div id="banner"><div class="big" id="bannerTitle"></div><div class="sub" id="bannerSub"></div></div>
    <div id="msg"></div>
    <section id="ctx"></section>
    <section>
      <div class="row">
        <button class="primary" id="endBtn" title="End the current phase">End phase</button>
        <button id="undoBtn" title="Take back the last action (not die rolls)">Undo</button>
        <button id="saveBtn">Save</button>
        <button id="loadBtn">Load</button>
        <a href="/api/record"><button>Record</button></a>
        <a href="/replay" target="_blank"><button>Replay</button></a>
        <button id="newBtn">New game</button>
      </div>
    </section>
    <section>
      <h2>Scores</h2><div id="scores"></div>
      <h2>Log</h2><div id="log" class="mono"></div>
      <h2>Layers</h2><div id="layers" class="row"></div>
      <h2>Type an action</h2>
      <input id="tokenbox" placeholder="e.g. 10/5-0407   CCB/7+CCR/7>0509   !0509   .">
      <div class="hint">Any notation token; Enter to submit.</div>
      <h2>Position</h2>
      <textarea id="position" readonly></textarea>
      <div class="row"><button id="copyPos">Copy position</button><span id="copied" class="hint"></span></div>
    </section>
  </aside>
</main>
<dialog id="newDlg">
  <form method="dialog">
    <h3 style="margin-top:0">New game</h3>
    <div id="optBoxes"></div>
    <p><label>Dice seed (blank = random) <input id="seedBox" size="8"></label></p>
    <div class="row"><button value="cancel">Cancel</button><button class="primary" id="startNew" value="ok">Start</button></div>
  </form>
</dialog>
<dialog id="loadDlg" style="width:min(640px, 92vw)">
  <h3 style="margin-top:0">Load a game</h3>
  <div class="hint" id="saveFolder"></div>
  <div id="saveList" style="max-height:280px; overflow:auto; margin:6px 0 12px"></div>
  <h2>Open a record file</h2>
  <input type="file" id="loadFile" accept=".txt,text/plain">
  <h2>Or paste a record or a position string</h2>
  <textarea id="loadText" style="width:100%; height:90px; font:11px/1.35 ui-monospace, Menlo, monospace"></textarea>
  <div id="loadMsg" class="hint" style="color:var(--warn)"></div>
  <div class="row" style="margin-top:8px"><button id="loadPaste" class="primary">Load pasted text</button><button id="loadClose">Close</button></div>
</dialog>
<script>
const S = %%STATIC%%;
const NS = "http://www.w3.org/2000/svg";
const dyn = document.getElementById("dyn"), ui = document.getElementById("ui"), hover = document.getElementById("hover");
let G = null;                       // game state from the server
let sel = null, selMode = null;     // movement selection
let routeMode = false, route = [];  // exact-route building
let target = null, attackers = new Set(), supporters = new Set(), oddsInfo = null;
const layerOn = {"control": true, "declared": true, "action": true, "awaiting": true};
Object.keys(S.factions).forEach(f => layerOn["zoc:" + f] = false);

// ------------------------------------------------------------ server I/O
async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json();
  if (j.state) { G = j.state; }
  return j;
}
async function submit(action) {
  const j = await api("/api/submit", {action});
  if (!j.ok) { say(j.error, true); render(); return false; }
  clearSel(); say(""); render(); return true;
}
function say(text, err) {
  const m = document.getElementById("msg");
  m.textContent = text || ""; m.className = text ? (err ? "err" : "info") : "";
}
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));

// ------------------------------------------------------------- selection
function clearSel() { sel = null; selMode = null; routeMode = false; route = []; target = null;
  attackers = new Set(); supporters = new Set(); oddsInfo = null; hover.innerHTML = ""; }
function phase() { return G.status.phase; }
function pending() { return G.status.awaiting; }
function unitEl(uid) { return [...dyn.querySelectorAll(".unit")].find(e => e.dataset.uid === uid); }
function ring(uid, colour, width, dash, fill) {
  const el = unitEl(uid); if (!el) return "";
  const b = el.getBBox(), p = 3;
  return `<rect x="${b.x-p}" y="${b.y-p}" width="${b.width+2*p}" height="${b.height+2*p}" rx="5" fill="${fill||"none"}" fill-opacity="0.25" stroke="${colour}" stroke-width="${width}" ${dash ? `stroke-dasharray="${dash}"` : ""}/>`;
}
function selectUnit(uid) {
  if (sel === uid) { clearSel(); render(); return; }
  clearSel(); sel = uid;
  const modes = G.moves[uid] ? Object.keys(G.moves[uid]) : [];
  selMode = (S.unitModes[uid] || []).find(m => modes.includes(m)) || modes[0] || null;
  render();
}

// ------------------------------------------------------------------ draw
function render() {
  if (!G) return;
  const st = G.status;
  const fac = S.factions[st.awaiting && st.awaiting.faction ? st.awaiting.faction : st.faction] || {accent: "#444"};
  const banner = document.getElementById("banner");
  banner.style.background = st.over ? "#37474f" : fac.accent;
  document.getElementById("bannerTitle").textContent = st.over ? "Game over" :
    `Turn ${st.turn} · ${st.faction} ${st.phase === "move" ? "movement" : "combat"}`;
  document.getElementById("bannerSub").textContent = st.over ?
    (G.result.winner ? `${G.result.winner} wins — ${G.result.label} (${G.result.margin} VP)` : G.result.label) :
    st.awaiting ? `${st.awaiting.faction || "Owner"} must choose: ${st.awaiting.kind}` :
    st.phase === "move" ? "Move units, then End phase" :
    (G.declaring ? "Declare combats, then resolve them" : "Resolve the declared combats");

  const order = ["control"].concat(Object.keys(S.factions).map(f => "zoc:" + f), ["declared", "units", "awaiting", "action"]);
  dyn.innerHTML = order.filter(k => k === "units" || layerOn[k]).map(k => `<g>${G.layers[k] || ""}</g>`).join("");
  drawUI();
  drawPanel();
  document.getElementById("endBtn").disabled = !G.canEnd;
  document.getElementById("undoBtn").disabled = !G.canUndo;
  document.getElementById("scores").innerHTML = Object.entries(G.scores).map(([f, v]) => `<span class="chip">${esc(f)}: ${v}</span>`).join("");
  document.getElementById("log").innerHTML = G.log.slice().reverse().map(e =>
    `<div><b>${esc(e.token || "")}</b> <span class="hint">T${e.turn} ${esc(e.faction)} ${esc(e.phase)}</span>${eventsText(e.events)}</div>`).join("") || "<div class='hint'>No actions yet.</div>";
  document.getElementById("position").value = G.position;
}

function eventsText(evs) {
  const bits = [];
  for (const e of evs || []) {
    if (e.event === "combat") bits.push(`${e.result} (roll ${e.roll}, ${e.column})`);
    else if (e.event === "retreat") bits.push(`retreat ${e.unit} → ${e.path.join("-")}${e.forced ? " (forced)" : ""}`);
    else if (e.event === "combat_done" && e.eliminated.length) bits.push(`eliminated ${e.eliminated.join(", ")}`);
    else if (e.event === "advance" && e.unit) bits.push(`advance ${e.unit} → ${e.path.join("-")}`);
    else if (e.event === "exit") bits.push(`${e.unit} exits`);
    else if (e.event === "phase_end" && e.result) bits.push(`game over: ${e.result.label}`);
  }
  return bits.length ? "<br>" + bits.map(esc).join(" · ") : "";
}

function drawUI() {
  const out = [];
  const st = G.status, s = S.size;
  if (st.over || st.awaiting) { ui.innerHTML = ""; return; }
  if (phase() === "move") {
    if (!sel) {
      Object.keys(G.moves).forEach(uid => out.push(ring(uid, "#f9a825", 2, "4 3")));
    } else {
      out.push(ring(sel, "#ff6f00", 3));
      const dests = (G.moves[sel] || {})[selMode] || {};
      if (!routeMode) {
        for (const [d, info] of Object.entries(dests)) {
          const [x, y] = S.centers[d];
          const cost = info.cost === null ? "∞" : info.cost;
          if (S.kinds[d] === "hex") {
            out.push(`<use href="#hx-sel" x="${x}" y="${y}"/>`);
            out.push(`<text x="${x}" y="${y + s*0.13}" font-size="${s*0.36}" text-anchor="middle" font-weight="bold" fill="#5d4037">${cost}</text>`);
          } else {
            out.push(`<g class="dest" data-dest="${esc(d)}"><circle cx="${x}" cy="${y}" r="${s*0.42}" fill="#ffeb3b" fill-opacity="0.8" stroke="#f9a825" stroke-width="2"/><text x="${x}" y="${y + s*0.12}" font-size="${s*0.3}" text-anchor="middle" font-weight="bold">${esc(d)} ${cost}</text></g>`);
          }
        }
      } else {
        const u = G.units[sel];
        const pts = [u.loc].concat(route).map(h => S.centers[h].join(",")).join(" ");
        out.push(`<polyline points="${pts}" fill="none" stroke="#e65100" stroke-width="4" stroke-dasharray="7 4" stroke-linejoin="round"/>`);
        route.forEach((h, i) => { const [x, y] = S.centers[h];
          out.push(`<circle cx="${x}" cy="${y}" r="${s*0.2}" fill="#e65100"/><text x="${x}" y="${y + s*0.08}" font-size="${s*0.22}" text-anchor="middle" fill="#fff">${i+1}</text>`); });
      }
    }
  } else if (G.declaring) {
    for (const [uid, opt] of Object.entries(G.combat)) {
      out.push(ring(uid, "#b71c1c", uid === target ? 4 : 2, uid === target ? null : "4 3"));
    }
    if (target) {
      const opt = G.combat[target];
      opt.attackers.forEach(a => out.push(ring(a, "#1b7d2e", attackers.has(a) ? 4 : 2, attackers.has(a) ? null : "3 3", attackers.has(a) ? "#1b7d2e" : null)));
      opt.support.forEach(a => { if (!opt.attackers.includes(a)) out.push(ring(a, "#6a1b9a", supporters.has(a) ? 4 : 2, supporters.has(a) ? null : "3 3", supporters.has(a) ? "#6a1b9a" : null)); });
    }
  }
  ui.innerHTML = out.join("");
}

function unitLabel(uid) { const u = G.units[uid]; return `${uid} <span class="hint">${u.type} ${u.cf}-${u.mf}</span>`; }

function drawPanel() {
  const st = G.status, c = [];
  if (st.over) {
    const r = G.result;
    c.push(`<div class="box"><b>${r.winner ? esc(r.winner) + " wins" : "Draw"}</b> — ${esc(r.label)}<br>` +
      Object.entries(r.scores).map(([f, v]) => `${esc(f)} ${v}`).join(" · ") + `</div><div class="hint">Use Replay to step through the game, or New game.</div>`);
  } else if (st.awaiting) {
    const aw = st.awaiting;
    const what = aw.kind === "retreat" ? `Retreat route for <b>${esc(aw.who)}</b>` :
                 aw.kind === "advance" ? "Advance after combat (or decline)" : "Remove an over-stacked unit";
    c.push(`<div class="box await"><b>${esc(aw.faction || "Owner")}</b> decides. ${what}<div class="row" style="margin-top:6px">` +
      aw.options.map((o, i) => `<button class="opt" data-tok="${esc(o)}">${i+1}. ${o === "=" ? "decline" : esc(o)}</button>`).join("") +
      `</div><div class="hint">Numbers match the purple markers on the map; keys 1–9 work too.</div></div>`);
  } else if (phase() === "move") {
    if (!sel) {
      const ids = Object.keys(G.moves);
      c.push(`<div class="hint">Click one of your counters (dashed outline = can still move). ${ids.length} unit${ids.length === 1 ? "" : "s"} left.</div>`);
      c.push(`<div>` + ids.map(u => `<span class="chip pick" data-uid="${esc(u)}">${esc(u)}</span>`).join("") + `</div>`);
    } else {
      const modes = Object.keys(G.moves[sel] || {});
      const u = G.units[sel];
      c.push(`<div class="box"><b>${unitLabel(sel)}</b><br><span class="hint">at ${esc(u.loc)}</span>`);
      if (modes.length > 1) c.push(`<div class="row" style="margin-top:6px">` + modes.map(m => `<button class="mode ${m === selMode ? "on" : ""}" data-mode="${esc(m)}">${esc(m)}</button>`).join("") + `</div>`);
      if (selMode === (S.unitModes[sel] || [])[0] || modes.length === 1) {
        c.push(`<div class="row" style="margin-top:6px"><button id="routeBtn" class="${routeMode ? "on" : ""}">Exact route</button>` +
          (routeMode ? `<button id="routeGo" class="primary" ${route.length ? "" : "disabled"}>Move along route</button><button id="routeBack" ${route.length ? "" : "disabled"}>Back one</button>` : "") + `</div>`);
      }
      c.push(routeMode ? `<div class="hint">Click hexes in order (map edges too); the server checks the route.</div>`
                       : `<div class="hint">Click a yellow hex to move by the cheapest route (number = MF). Esc to cancel.</div>`);
      c.push(`</div>`);
    }
  } else {
    if (G.declaring) {
      const targets = Object.keys(G.combat);
      if (!target) {
        c.push(`<div class="hint">Click an enemy counter outlined in red to plan an attack${targets.length ? "" : " — none can be attacked"}.</div>`);
      } else {
        const opt = G.combat[target];
        c.push(`<div class="box"><b>Target:</b> ${unitLabel(target)} in ${esc(opt.hex)}<h2>Attackers</h2><div>` +
          opt.attackers.map(a => `<span class="chip att ${attackers.has(a) ? "sel" : ""}" data-uid="${esc(a)}">${esc(a)}</span>`).join("") + `</div>` +
          (opt.support.filter(a => !opt.attackers.includes(a)).length ? `<h2>Support</h2><div>` + opt.support.filter(a => !opt.attackers.includes(a)).map(a => `<span class="chip sup ${supporters.has(a) ? "sel" : ""}" data-uid="${esc(a)}">${esc(a)}</span>`).join("") + `</div>` : "") +
          (oddsInfo ? `<div style="margin-top:8px"><span class="odds">${esc(oddsInfo.label)}</span> <span class="hint">${oddsInfo.attack} vs ${oddsInfo.defense} (diff ${oddsInfo.raw_diff}), shifts ⇐${oddsInfo.left} ⇒${oddsInfo.right}</span></div>` : "") +
          `<div class="row" style="margin-top:8px"><button class="primary" id="declareBtn" ${attackers.size ? "" : "disabled"}>Declare</button><button id="cancelTarget">Cancel</button></div></div>`);
      }
    }
    if (G.declared.length) {
      c.push(`<h2>Declared combats</h2>` + G.declared.map(d =>
        `<div class="box row"><span>${esc(d.attackers.join("+"))}${d.support.length ? "^" + esc(d.support.join("+")) : ""} → <b>${esc(d.defender)}</b> (${esc(d.hex)}) ${d.label ? `<span class="chip">${esc(d.label)}</span>` : ""}</span>` +
        (d.resolved ? `<span class="hint">resolved</span>` : `<button class="primary resolve" data-def="${esc(d.defender)}">Resolve</button>`) + `</div>`).join(""));
      if (G.declaring) c.push(`<div class="hint">Resolving the first combat closes declarations (§9).</div>`);
    }
    if (!G.declared.length && !Object.keys(G.combat).length) c.push(`<div class="hint">No attacks possible. End phase.</div>`);
  }
  document.getElementById("ctx").innerHTML = c.join("");
}

// --------------------------------------------------------------- clicks
async function refreshOdds() {
  oddsInfo = null;
  if (target && attackers.size) {
    const j = await api("/api/odds", {attackers: [...attackers], support: [...supporters], target});
    oddsInfo = j.ok ? j.odds : null; if (!j.ok) say(j.error, true);
  }
  render();
}

function hexAt(ev) {
  const h = ev.target.closest("[data-hex]"); if (h) return h.dataset.hex;
  const svg = document.getElementById("board"), pt = svg.createSVGPoint();
  pt.x = ev.clientX; pt.y = ev.clientY;
  const p = pt.matrixTransform(svg.getScreenCTM().inverse());
  let best = null, bd = 1e18;
  for (const [k, [x, y]] of Object.entries(S.centers)) { const d = (x-p.x)**2 + (y-p.y)**2; if (d < bd) { bd = d; best = k; } }
  return bd < (S.size*S.size) ? best : null;
}

document.getElementById("board").addEventListener("click", async ev => {
  if (!G || G.status.over || G.status.awaiting) return;
  const unitG = ev.target.closest(".unit"), destG = ev.target.closest(".dest");
  const uid = unitG ? unitG.dataset.uid : null;
  if (phase() === "move") {
    if (sel && routeMode) { const h = destG ? destG.dataset.dest : hexAt(ev); if (h && h !== G.units[sel].loc) { route.push(h); render(); } return; }
    if (sel && destG) { await moveTo(destG.dataset.dest); return; }
    if (uid && G.moves[uid]) { selectUnit(uid); return; }
    if (sel) { const h = hexAt(ev); const dests = (G.moves[sel] || {})[selMode] || {};
      if (h && dests[h]) { await moveTo(h); return; } }
    if (uid) say(`${uid} can't move now.`, true);
    clearSel(); render(); return;
  }
  if (!G.declaring || !uid) return;
  if (G.combat[uid]) { target = uid; attackers = new Set(); supporters = new Set(); oddsInfo = null; say(""); render(); return; }
  if (target) {
    const opt = G.combat[target];
    if (opt.attackers.includes(uid)) { attackers.has(uid) ? attackers.delete(uid) : attackers.add(uid); supporters.delete(uid); }
    else if (opt.support.includes(uid)) { supporters.has(uid) ? supporters.delete(uid) : supporters.add(uid); }
    else { say(`${uid} can't join this attack.`, true); return; }
    await refreshOdds();
  } else say("Pick an enemy target first.", true);
});

document.getElementById("board").addEventListener("mousemove", ev => {
  if (!G || !sel || routeMode || phase() !== "move" || G.status.awaiting) { hover.innerHTML = ""; return; }
  const destG = ev.target.closest(".dest");
  const h = destG ? destG.dataset.dest : hexAt(ev);
  const info = ((G.moves[sel] || {})[selMode] || {})[h];
  hover.innerHTML = info ? `<polyline points="${info.path.map(n => S.centers[n].join(",")).join(" ")}" fill="none" stroke="#263238" stroke-width="3" stroke-opacity="0.7" stroke-dasharray="6 4"/>` : "";
});

async function moveTo(dest) {
  const modes = S.unitModes[sel] || [];
  const tok = `${sel}-${dest}` + (selMode && selMode !== modes[0] ? "@" + selMode : "");
  await submit(tok);
}

document.getElementById("ctx").addEventListener("click", async ev => {
  const t = ev.target.closest("button, .chip"); if (!t) return;
  if (t.classList.contains("opt")) return submit(t.dataset.tok);
  if (t.classList.contains("pick")) return selectUnit(t.dataset.uid);
  if (t.classList.contains("mode")) { selMode = t.dataset.mode; routeMode = false; route = []; return render(); }
  if (t.id === "routeBtn") { routeMode = !routeMode; route = []; hover.innerHTML = ""; return render(); }
  if (t.id === "routeBack") { route.pop(); return render(); }
  if (t.id === "routeGo") return submit(`${sel}-${[G.units[sel].loc].concat(route).join("-")}`);
  if (t.classList.contains("att") || t.classList.contains("sup")) {
    const u = t.dataset.uid, set = t.classList.contains("att") ? attackers : supporters;
    set.has(u) ? set.delete(u) : set.add(u); return refreshOdds();
  }
  if (t.id === "declareBtn") {
    const tok = [...attackers].join("+") + (supporters.size ? "^" + [...supporters].join("+") : "") + ">" + target;
    return submit(tok);
  }
  if (t.id === "cancelTarget") { clearSel(); return render(); }
  if (t.classList.contains("resolve")) return submit("!" + t.dataset.def);
});

document.addEventListener("keydown", ev => {
  if (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA") return;
  if (ev.key === "Escape") { clearSel(); say(""); render(); }
  if (G && G.status.awaiting && /^[1-9]$/.test(ev.key)) {
    const o = G.status.awaiting.options[+ev.key - 1]; if (o) submit(o);
  }
});

document.getElementById("endBtn").onclick = () => submit(".");
document.getElementById("undoBtn").onclick = async () => { const j = await api("/api/undo", {}); clearSel(); say(j.ok ? "Undone." : j.error, !j.ok); render(); };
document.getElementById("saveBtn").onclick = async () => { const j = await api("/api/save", {}); say(j.ok ? "Saved to " + j.path : j.error, !j.ok); };
document.getElementById("tokenbox").addEventListener("keydown", async ev => {
  if (ev.key === "Enter" && ev.target.value.trim()) { if (await submit(ev.target.value.trim())) ev.target.value = ""; }
});
document.getElementById("copyPos").onclick = () => navigator.clipboard && navigator.clipboard.writeText(G.position).then(() => {
  const c = document.getElementById("copied"); c.textContent = "copied"; setTimeout(() => c.textContent = "", 1200); });

const dlg = document.getElementById("newDlg");
document.getElementById("optBoxes").innerHTML = Object.entries(S.options).map(([o, def]) =>
  `<div><label><input type="checkbox" class="optbox" value="${esc(o)}" ${def ? "checked" : ""}> ${esc(o.replace(/_/g, " "))}</label></div>`).join("");
document.getElementById("newBtn").onclick = () => {
  document.querySelectorAll(".optbox").forEach(b => b.checked = (G.options || []).includes(b.value));
  dlg.showModal();
};
dlg.addEventListener("close", async () => {
  if (dlg.returnValue !== "ok") return;
  const options = [...document.querySelectorAll(".optbox")].filter(b => b.checked).map(b => b.value);
  const seed = document.getElementById("seedBox").value.trim();
  const j = await api("/api/new", {options, seed: seed ? +seed : null});
  clearSel(); say(j.ok ? "New game started." : j.error, !j.ok); render();
});

// ------------------------------------------------------------------ load
const loadDlg = document.getElementById("loadDlg");
async function doLoad(body) {
  const j = await api("/api/load", body);
  if (!j.ok) { document.getElementById("loadMsg").textContent = j.error; return; }
  loadDlg.close(); clearSel(); say("Game loaded — keep playing."); render();
}
document.getElementById("loadBtn").onclick = async () => {
  document.getElementById("loadMsg").textContent = "";
  const j = await (await fetch("/api/saves")).json();
  document.getElementById("saveFolder").textContent = "Saved games in " + j.folder;
  document.getElementById("saveList").innerHTML = j.saves.length ?
    `<table class="dl" style="width:100%">` + j.saves.map(s =>
      `<tr><td class="mono">${esc(s.name)}${s.auto ? ' <span class="chip">auto</span>' : ""}</td><td>${esc(s.where)}</td><td class="hint">${s.actions} actions · ${esc(s.modified)}</td>` +
      `<td><button class="loadName" data-name="${esc(s.name)}">Load</button></td></tr>`).join("") + `</table>`
    : `<div class="hint">No saved games yet. Use Save; every game is also autosaved after each action.</div>`;
  loadDlg.showModal();
};
document.getElementById("saveList").addEventListener("click", ev => {
  const b = ev.target.closest(".loadName"); if (b) doLoad({name: b.dataset.name});
});
document.getElementById("loadFile").addEventListener("change", async ev => {
  const f = ev.target.files[0]; if (!f) return;
  doLoad({record: await f.text()}); ev.target.value = "";
});
document.getElementById("loadPaste").onclick = () => {
  const text = document.getElementById("loadText").value.trim(); if (!text) return;
  const isRecord = text.startsWith("[") || text.includes("|");
  doLoad(isRecord ? {record: text} : {position: text});
};
document.getElementById("loadClose").onclick = () => loadDlg.close();

const lw = document.getElementById("layers");
[["control", "control"]].concat(Object.keys(S.factions).map(f => ["zoc:" + f, "ZOC " + f]),
  [["declared", "declared"], ["action", "last action"], ["awaiting", "decision options"]]).forEach(([k, label]) => {
  const l = document.createElement("label"); l.className = "tg";
  const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = layerOn[k];
  cb.onchange = () => { layerOn[k] = cb.checked; render(); };
  l.append(cb, document.createTextNode(label)); lw.append(l);
});

api("/api/state").then(render);
</script>
</body></html>
"""
