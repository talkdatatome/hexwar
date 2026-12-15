"""Self-contained HTML replay viewer.

    python -m hexwar.render.viewer game.txt viewer.html [--pack drive_on_metz]

Replays a record step by step. For every step the viewer stores the action
token, its events, the position string, scores, and pre-rendered SVG
layers, so the page never needs the engine. Interactive tools work from a
small static geometry table: click a unit to see its legal moves, click a
hex to see hop distances or a movement mode's step costs.
"""
from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

from ..content import load_pack
from ..match import Match
from ..scoring import score
from .svg import Renderer


def _cost_label(sc):
    if not sc.passable:
        return "x"
    if sc.kind == "all_remaining":
        return "all"
    return str(sc.value)


def _static_data(r: Renderer):
    st = r.state
    b = st.board
    lay = r.lay
    adj = {h: b.neighbors(h) for h in b.hex_ids()}
    costs = {}
    for name, mode in st.content.modes.items():
        if mode.kind != "path":
            continue
        table = {}
        for u in lay.centers:
            out = {}
            for v in adj.get(u, []):
                out[v] = _cost_label(st.masks.cost(name, u, v))
            for v, sc in st.masks.out_steps(name, u):
                out[v] = _cost_label(sc)
            if out:
                table[u] = out
        costs[name] = table
    mids = {}
    for u, vs in adj.items():
        for v in vs:
            mids[f"{u}>{v}"] = [round(c, 1) for c in lay.edge_mid(u, v)]
    return {
        "centers": {k: [round(x, 1), round(y, 1)] for k, (x, y) in lay.centers.items()},
        "adj": adj, "costs": costs, "mids": mids, "size": lay.size,
        "factions": list(st.content.factions),
        "fac_colours": {f: c["accent"] for f, c in r.fac.items()},
    }


def build_steps(content, record_text: str) -> tuple[Renderer, list[dict]]:
    options, start, _ = Match._parse_record(record_text)
    if start is not None:
        m = Match.from_position(content, start, trusted_rolls=True)
    else:
        m = Match(content, options=options, trusted_rolls=True)
    r = Renderer(m.state)

    def capture(token, events, prev_locs):
        st = m.state
        return {
            "token": token, "events": events, "position": m.position(), "status": m.status(),
            "scores": score(st),
            "offmap": sorted(f"{u.id} ({u.status})" for u in st.units.values()
                             if u.status in ("exited", "eliminated")),
            "layers": r.dynamic_layers(m, events, prev_locs),
        }

    steps = [capture("start", [], {})]
    for tok in Match.record_tokens(record_text):
        prev = {u.id: u.loc for u in m.state.units.values()}
        res = m.submit(tok)
        steps.append(capture(res["played"] or tok, res["events"], prev))
    return r, steps


def build_viewer(content, record_text: str, title: str | None = None) -> str:
    r, steps = build_steps(content, record_text)
    pool, index = [], {}
    for st in steps:   # store each distinct layer string once
        refs = {}
        for k, v in st["layers"].items():
            if v not in index:
                index[v] = len(pool)
                pool.append(v)
            refs[k] = index[v]
        st["layers"] = refs
    data = {"static": _static_data(r), "steps": steps, "pool": pool, "record": record_text}
    svg_open = (f'<svg id="board" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {r.lay.width:.1f} '
                f'{r.lay.height:.1f}" font-family="Helvetica, Arial, sans-serif">')
    board = svg_open + r.defs() + f'<g id="base">{r.base()}</g><g id="dyn"></g><g id="toolg"></g></svg>'
    title = title or f"{content.name} replay"
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return (_TEMPLATE.replace("%%TITLE%%", escape(title))
            .replace("%%BOARD%%", board)
            .replace("%%DATA%%", payload))


def write_viewer(content, record_text: str, path, title=None) -> Path:
    p = Path(path)
    p.write_text(build_viewer(content, record_text, title))
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build an HTML replay viewer from a game record.")
    ap.add_argument("record")
    ap.add_argument("out")
    ap.add_argument("--pack", default="drive_on_metz")
    ap.add_argument("--title")
    a = ap.parse_args(argv)
    content = load_pack(a.pack)
    write_viewer(content, Path(a.record).read_text(), a.out, a.title)
    print(f"wrote {a.out}")


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<style>
  :root { --ink:#1d1d1b; --muted:#6b6a63; --line:#d8d4c7; --bg:#f7f5ef; --accent:#8b1e1e; }
  * { box-sizing: border-box; }
  body { margin:0; font: 14px/1.4 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color:var(--ink); background:var(--bg); }
  header { display:flex; align-items:center; gap:14px; padding:10px 16px; border-bottom:1px solid var(--line); background:#fff; flex-wrap:wrap; }
  header h1 { font-size:16px; margin:0; font-weight:650; }
  .nav { display:flex; align-items:center; gap:6px; }
  .nav button { font:inherit; padding:4px 10px; border:1px solid var(--line); background:#fff; border-radius:6px; cursor:pointer; }
  .nav button:hover { background:#f0ede4; }
  #slider { width:min(420px, 40vw); }
  #stepno { font-variant-numeric: tabular-nums; color:var(--muted); min-width:90px; }
  main { display:grid; grid-template-columns: minmax(0, 1fr) 360px; gap:0; height: calc(100vh - 56px); }
  #boardwrap { overflow:auto; padding:8px; }
  #board { width:100%; height:auto; max-height: calc(100vh - 72px); display:block; }
  aside { border-left:1px solid var(--line); background:#fff; overflow:auto; padding:12px 14px; }
  aside h2 { font-size:11px; letter-spacing:.06em; text-transform:uppercase; color:var(--muted); margin:14px 0 6px; }
  #token { font: 600 18px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace; word-break:break-all; }
  #phase { color:var(--muted); }
  .mono { font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
  #events div { padding:2px 0; border-bottom:1px dotted #eee; overflow-wrap:anywhere; }
  #position { width:100%; height:110px; resize:vertical; font: 11px/1.35 ui-monospace, Menlo, monospace; border:1px solid var(--line); border-radius:6px; padding:6px; }
  .row { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  .chip { display:inline-block; padding:1px 7px; border-radius:10px; background:#efece3; margin:1px 3px 1px 0; }
  .await { background:#f3e5f5; border:1px solid #ce93d8; border-radius:6px; padding:6px 8px; }
  label.tg { display:inline-flex; gap:4px; align-items:center; margin-right:8px; cursor:pointer; }
  #hint { color:var(--muted); font-size:12px; }
  .mv { display:none; } .mv.sel { display:inline; }
  #dyn polygon, #dyn polyline, #dyn circle, #dyn path, #dyn text, #dyn rect, #toolg * { pointer-events:none; }
  #dyn .unit, #dyn .unit * { pointer-events:auto; }
  .unit.sel rect:first-of-type { stroke:#ff6f00; stroke-width:3; }
  .layer-hexids .hexid { display:none; }
  button.small { font:inherit; font-size:12px; padding:2px 8px; border:1px solid var(--line); background:#fff; border-radius:5px; cursor:pointer; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; height:auto; } aside { border-left:0; border-top:1px solid var(--line); } }
</style></head>
<body>
<header>
  <h1>%%TITLE%%</h1>
  <div class="nav">
    <button id="first" title="Home">⏮</button><button id="prev" title="←">◀</button>
    <input id="slider" type="range" min="0" value="0">
    <button id="next" title="→">▶</button><button id="last" title="End">⏭</button>
    <span id="stepno"></span>
  </div>
</header>
<main>
  <div id="boardwrap">%%BOARD%%</div>
  <aside>
    <div id="phase"></div>
    <div id="token"></div>
    <div id="awaiting"></div>
    <h2>Events</h2><div id="events" class="mono"></div>
    <h2>Scores</h2><div id="scores"></div>
    <h2>Off map</h2><div id="offmap" class="mono"></div>
    <h2>Layers</h2>
    <div id="layers" class="row"></div>
    <h2>Tool</h2>
    <div class="row">
      <select id="toolsel"></select>
      <button class="small" id="clear">clear</button>
    </div>
    <div id="hint"></div>
    <h2>Position</h2>
    <textarea id="position" readonly></textarea>
    <div class="row"><button class="small" id="copypos">copy position</button><button class="small" id="copyrec">copy record</button><span id="copied" class="mono"></span></div>
  </aside>
</main>
<script>
const DATA = %%DATA%%;
const S = DATA.static, STEPS = DATA.steps, POOL = DATA.pool;
const NS = "http://www.w3.org/2000/svg";
const dyn = document.getElementById("dyn"), toolg = document.getElementById("toolg");
const slider = document.getElementById("slider");
slider.max = STEPS.length - 1;
let idx = 0, selected = null;

const LAYERS = [["control","control",true]];
S.factions.forEach(f => LAYERS.push(["zoc:"+f, "ZOC "+f, false]));
LAYERS.push(["declared","declared combats",true],["units","units",true],["action","last action",true],
            ["awaiting","decision options",true],["moves","legal moves (click unit)",true]);
const on = {};
const lw = document.getElementById("layers");
LAYERS.forEach(([key,label,def]) => {
  on[key] = def;
  const l = document.createElement("label"); l.className = "tg";
  const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = def;
  cb.onchange = () => { on[key] = cb.checked; draw(); };
  l.append(cb, document.createTextNode(label)); lw.append(l);
});
{ const l = document.createElement("label"); l.className="tg";
  const cb = document.createElement("input"); cb.type="checkbox"; cb.checked = true;
  cb.onchange = () => document.getElementById("base").classList.toggle("layer-hexids", !cb.checked);
  l.append(cb, document.createTextNode("hex ids")); lw.append(l); }

const toolSel = document.getElementById("toolsel");
[["inspect","inspect: click a unit for legal moves"],["hops","hops: click a hex for hop distance"]]
  .concat(Object.keys(S.costs).map(m => ["cost:"+m, "step costs ("+m+"): click a hex"]))
  .forEach(([v,t]) => { const o = document.createElement("option"); o.value=v; o.textContent=t; toolSel.append(o); });
toolSel.onchange = () => { clearTool(); hint(); };
function hint() {
  const t = toolSel.value;
  document.getElementById("hint").textContent =
    t === "inspect" ? "Click a counter to show where it may move this phase (cost in MF; dashed = other modes)." :
    t === "hops" ? "Hop distance over the adjacency layer — what retreat 'away' rules and ranges use." :
    "Cost to step from the clicked hex into each neighbour (x = impassable, all = all remaining MF).";
}
hint();

function esc(s){ return String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c])); }

function draw() {
  const st = STEPS[idx];
  const order = ["control"].concat(S.factions.map(f=>"zoc:"+f), ["declared","moves","units","awaiting","action"]);
  dyn.innerHTML = order.filter(k => on[k]).map(k => `<g class="layer">${k in st.layers ? POOL[st.layers[k]] : ""}</g>`).join("");
  if (selected) highlight(selected);
}

function render() {
  const st = STEPS[idx];
  slider.value = idx;
  document.getElementById("stepno").textContent = `step ${idx} / ${STEPS.length-1}`;
  const s = st.status;
  document.getElementById("phase").textContent = `Turn ${s.turn} · ${s.faction} ${s.phase}` + (s.over ? " · GAME OVER" : "");
  document.getElementById("token").textContent = st.token;
  const aw = s.awaiting;
  document.getElementById("awaiting").innerHTML = aw ?
    `<div class="await"><b>Awaiting ${esc(aw.kind)}</b> from ${esc(aw.faction||"owner")}<br>` +
    aw.options.map((o,i)=>`<span class="chip mono">${i+1}. ${esc(o)}</span>`).join("") + "</div>" : "";
  document.getElementById("events").innerHTML = st.events.map(e => {
    const {event, ...rest} = e;
    return `<div><b>${esc(event)}</b> ${esc(JSON.stringify(rest))}</div>`; }).join("") || "<div>—</div>";
  document.getElementById("scores").innerHTML = Object.entries(st.scores).map(([f,v]) => `<span class="chip">${esc(f)}: ${v}</span>`).join("");
  document.getElementById("offmap").innerHTML = st.offmap.length ? st.offmap.map(esc).join("<br>") : "—";
  document.getElementById("position").value = st.position;
  clearTool();
  draw();
}

function go(i) { idx = Math.max(0, Math.min(STEPS.length-1, i)); render(); }
document.getElementById("first").onclick = () => go(0);
document.getElementById("prev").onclick = () => go(idx-1);
document.getElementById("next").onclick = () => go(idx+1);
document.getElementById("last").onclick = () => go(STEPS.length-1);
slider.oninput = () => go(+slider.value);
document.addEventListener("keydown", e => {
  if (e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
  if (e.key === "ArrowRight") go(idx+1); else if (e.key === "ArrowLeft") go(idx-1);
  else if (e.key === "Home") go(0); else if (e.key === "End") go(STEPS.length-1);
});

function highlight(uid) {
  dyn.querySelectorAll(".mv").forEach(g => g.classList.toggle("sel", g.dataset.uid === uid));
  dyn.querySelectorAll(".unit").forEach(g => g.classList.toggle("sel", g.dataset.uid === uid));
}
function clearTool() { toolg.innerHTML = ""; }

function txt(x, y, s, size, fill, weight) {
  const t = document.createElementNS(NS, "text");
  t.setAttribute("x", x); t.setAttribute("y", y); t.setAttribute("font-size", size);
  t.setAttribute("text-anchor", "middle"); t.setAttribute("fill", fill||"#000");
  if (weight) t.setAttribute("font-weight", weight);
  t.textContent = s; return t;
}
function hexPoly(h, scale, fill, op) {
  const [x,y] = S.centers[h], r = S.size*scale, p = [];
  for (let i=0;i<6;i++){ const a = Math.PI/3*i; p.push((x+r*Math.cos(a)).toFixed(1)+","+(y+r*Math.sin(a)).toFixed(1)); }
  const e = document.createElementNS(NS, "polygon");
  e.setAttribute("points", p.join(" ")); e.setAttribute("fill", fill); e.setAttribute("fill-opacity", op);
  e.setAttribute("pointer-events", "none"); return e;
}

document.getElementById("board").addEventListener("click", ev => {
  const unit = ev.target.closest(".unit");
  const hexEl = ev.target.closest("[data-hex]");
  const tool = toolSel.value;
  if (tool === "inspect") {
    if (unit) { selected = unit.dataset.uid === selected ? null : unit.dataset.uid; highlight(selected); }
    else { selected = null; highlight(null); }
    return;
  }
  let h = hexEl ? hexEl.dataset.hex : null;
  if (!h && unit) {   // clicking a counter: find the hex under it
    const pt = ev.target.ownerSVGElement.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
    const p = pt.matrixTransform(ev.target.ownerSVGElement.getScreenCTM().inverse());
    let best = null, bd = 1e9;
    for (const k of Object.keys(S.adj)) { const [x,y] = S.centers[k]; const d = (x-p.x)**2 + (y-p.y)**2; if (d < bd) { bd = d; best = k; } }
    h = best;
  }
  if (!h) return;
  clearTool();
  if (tool === "hops") {
    const dist = {[h]:0}, q = [h];
    while (q.length) { const x = q.shift(); for (const y of S.adj[x]||[]) if (!(y in dist)) { dist[y] = dist[x]+1; q.push(y); } }
    const max = Math.max(...Object.values(dist));
    for (const [k,d] of Object.entries(dist)) {
      toolg.append(hexPoly(k, 0.95, `hsl(${(1-d/max)*210+10},70%,55%)`, 0.35));
      const [x,y] = S.centers[k]; toolg.append(txt(x, y+S.size*0.15, d, S.size*0.42, "#111", "bold"));
    }
  } else if (tool.startsWith("cost:")) {
    const table = S.costs[tool.slice(5)][h] || {};
    toolg.append(hexPoly(h, 0.95, "#ff6f00", 0.35));
    for (const [v, c] of Object.entries(table)) {
      const m = S.mids[h+">"+v];
      const [x,y] = m || [(S.centers[h][0]+S.centers[v][0])/2, (S.centers[h][1]+S.centers[v][1])/2];
      const bg = document.createElementNS(NS, "circle");
      bg.setAttribute("cx", x); bg.setAttribute("cy", y); bg.setAttribute("r", S.size*0.22);
      bg.setAttribute("fill", c === "x" ? "#c62828" : "#fff"); bg.setAttribute("stroke", "#333");
      toolg.append(bg, txt(x, y+S.size*0.09, c, S.size*0.24, c === "x" ? "#fff" : "#111", "bold"));
    }
  }
});
document.getElementById("clear").onclick = () => { clearTool(); selected = null; highlight(null); };
function copy(text) { navigator.clipboard && navigator.clipboard.writeText(text).then(() => {
  const c = document.getElementById("copied"); c.textContent = "copied"; setTimeout(() => c.textContent = "", 1200); }); }
document.getElementById("copypos").onclick = () => copy(STEPS[idx].position);
document.getElementById("copyrec").onclick = () => copy(DATA.record);
render();
</script>
</body></html>
"""

if __name__ == "__main__":
    main()
