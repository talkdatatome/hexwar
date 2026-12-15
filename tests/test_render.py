"""Renderers produce well-formed, complete output."""
import re
import xml.etree.ElementTree as ET

from hexwar import Match
from hexwar.render import Renderer, build_viewer, render_svg, render_text
from hexwar.render.layout import Layout

FIG = ["2/5-0307", "10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510", ".",
       "CCB/7+CCR/7+11/5>0509;10/5>0507", "!0507#2", "!0509#1"]


def _fig9(dom):
    m = Match(dom, trusted_rolls=True)
    for tok in FIG:
        m.submit(tok)
    return m


def test_layout_edges_are_shared_sides(dom):
    m = Match(dom)
    lay = Layout(m.state.board, dom.map_spec, 30)
    (x1, y1), (x2, y2) = lay.edge("0608", "0708")
    corners_a = {(round(x), round(y)) for x, y in lay.corners("0608")}
    corners_b = {(round(x), round(y)) for x, y in lay.corners("0708")}
    shared = corners_a & corners_b
    assert {(round(x1), round(y1)), (round(x2), round(y2))} == shared


def test_svg_is_well_formed_and_has_all_layers(figmap):
    m = _fig9(figmap)
    svg = render_svg(m, layers=("control", "zoc:DE", "units", "declared", "awaiting", "moves"))
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert svg.count('class="hex"') == 99
    b = m.state.board
    loose = sum(1 for e in b.all_edges() if e.layer == "adjacency" and "river" in e.tags
                and not any(t.startswith("river:") for t in e.tags))
    lines = sum(len(r.lines) for r in b.rivers.values())
    assert svg.count('class="side-river"') == loose and svg.count('class="river-line"') == lines
    assert svg.count('class="road-net"') == len(b.road_networks)
    assert svg.count('class="unit"') == sum(u.status in ("map", "box") for u in m.state.units.values())
    assert "+4,+5" in svg                          # declared column label kept after resolution


def test_moves_layer_matches_engine(dom):
    m = Match(dom)
    r = Renderer(m.state)
    layer = r.moves(m)
    groups = re.findall(r'<g class="mv" data-uid="([^"]+)" data-mode="foot">', layer)
    assert set(groups) == {"357/90", "358/90", "2/5", "10/5", "11/5", "CCA/7", "CCB/7", "CCR/7"}


def test_text_render(figmap):
    m = _fig9(figmap)
    out = render_text(m, zoc="US")
    assert out.splitlines()[0] == "The Drive on Metz | turn 1 US combat"
    assert "G:Fhnjk" in out and "U:CCB/7" in out
    assert "awaiting advance (US): = =CCB/7-0509" in out


def test_viewer_builds_one_step_per_token(figmap):
    m = _fig9(figmap)
    m.submit("=11/5-0509-0608")
    m.submit(".")
    html = build_viewer(figmap, m.to_record())
    n_tokens = len(Match.record_tokens(m.to_record()))
    assert html.count('"token":') == n_tokens + 1
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), "duplicate element ids"
    assert "</script>" in html and html.count("<script>") == 1
