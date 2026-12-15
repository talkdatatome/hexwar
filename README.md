# hexwar

A data-driven, graph-based engine for hex-and-counter wargames. *The Drive on Metz* is
included as a content pack, and the tests reproduce the rulebook's worked examples.

```
python -m pytest            # 122 tests, standard library only (plus pytest)
python -m hexwar.play     # play in your browser (hotseat)
```

## Layers

| Layer | Module | What it holds |
|---|---|---|
| Topology | `graph.py`, `geometry.py` | `Board`: hex nodes, virtual **source** nodes (reinforcement boxes) and **sink** nodes (map edges). Edges sit in layers: `adjacency` (pure geometry), overlays (`road`, `rail`, …), `entry`, `exit`. All-pairs hop distance is precomputed. |
| Content | `content.py`, `predicates.py`, `packs/*.json` | Terrain, unit types, movement modes, ZOC policy, CRT, shifts, result effects, retreat rules, scoring, phases, map. Predicates are a closed JSON DSL, checked when the pack loads. |
| Static masks | `masks.py` | For each mode, the resolved cost of every step (`fixed`, `all_remaining`, `impassable`). Cost rules can only use static terms, so the whole table can be precomputed. |
| Engine | `movement.py`, `relations.py`, `combat.py`, `scoring.py`, `game.py`, `state.py` | Fixed primitives: constrained Dijkstra, ZOC/range relations, a staged combat pipeline, retreat search, control updates, scoring triggers, the phase loop. |

**Recompute contract:** changing the board in any way (`set_terrain`, `add_edge`,
`add_edge_tags`, `add_node_tags`, …) bumps `board.version`. After that, every derived
query raises `StaleBoardError` until you call `state.recompute()`.

## How the rules map onto the graph

* **Movement cost**: an ordered list of `(predicate, cost)` rules for each mode. The
  first match wins. In Drive on Metz: road → 1, exit to a sink → cost of the hex being
  left, river → all MF (first step only), otherwise → terrain cost of the target hex.
* **ZOC**: the adjacency neighbours of each unit, filtered by `exerted_by` and
  `blocked_by`. Entering means `stop` / `forbidden` / `ignore`, set per mode. Tactical
  withdrawal is a ZOC *exception* defined in the data.
* **Combat**: eligibility (capability role + range) → strength → clamped differential →
  CRT column → left/right shifts (each with its own combine policy) → table lookup →
  effect list (`retreat`, `advance`, `eliminate`). Choices go through
  `chooser(kind, who, options)`.
* **Retreat**: DFS over adjacency. `forbid` (occupied, into ZOC, across a tag) and
  `away` rules come from the data. Terrain must be passable in the unit's primary mode.
* **Scoring**: `streak` (with latching), `exit` (points can depend on the turn, e.g.
  `["sub", 8, "turn"]`), `control_at_end`. Victory levels and the draw label are data too.

## Tests and your map data

The tests come in two kinds:
* **Rulebook-figure tests** (Figs. 3–9) run on the real map in
  `packs/drive_on_metz.json`. They check that the map data agrees with the
  rulebook's worked examples. When one fails after a map edit, the message names the
  hex. Either the map or the figure is wrong.
* **Generic rule tests** (rivers, roads, ZOC, withdrawal, retreats, water, rail, and
  so on) run on a flat copy of the pack: every hex clear, with no rivers or roads.
  Each test adds exactly the terrain it needs, so editing the real map never breaks
  them.

## Turn protocol (`notation.py`, `match.py`)

A `Match` is a session that other programs drive with actions. You can send each
action as a compact token (like chess notation) or as JSON. Both forms map
one-to-one onto the same action objects.

| Action | Compact | JSON |
|---|---|---|
| Move (cheapest route) | `10/5-0407` | `{"type":"move","unit":"10/5","to":"0407"}` |
| Move (exact route) | `CCB/7-0110-0210-0311-0410-0510` | `{"type":"move","unit":"CCB/7","path":[...]}` |
| Move with mode / exit | `2/5-0903@rail`, `11/5-E` | `"mode":"rail"`, `"to":"E"` |
| Declare combat(s) | `CCB/7+CCR/7+11/5>0509;10/5>0507` | `{"type":"declare","combats":[{"attackers":[...],"target":"0509","support":[]}]}` |
| Support fire | `10/5>0507^155/XX` | `"support":["155/XX"]` |
| Resolve a declared combat | `!0509` (recorded as `!0509#1:D2`) | `{"type":"resolve","target":"0509"}` |
| Retreat decision | `<Fhnjkr/462-0608-0607` | `{"type":"retreat","unit":"...","path":[...]}` |
| Advance / decline | `=11/5-0509-0608`, `=` | `{"type":"advance","unit":"11/5","path":[...]}`, `"unit":null` |
| Remove an over-stacked unit | `~10/5` | `{"type":"remove","unit":"10/5"}` |
| End phase | `.` | `{"type":"end"}` |

* **Route rules:** a single hex means "go here by the cheapest route". Two or more hexes
  are an exact route. To force an exact one-step route, start the route with the
  unit's own hex.
* **Combat follows §9:** the attacker makes one or more `declare` actions, then
  `resolve`s the declared combats in any order. The first `resolve` closes declarations.
* **Who answers decisions:** `submit()` returns `awaiting` with the decision kind, the
  faction that must answer (the defender answers its own retreats) and the legal option
  tokens. A forced retreat (only one legal route) is applied automatically.
* **Dice:** the server rolls. A `#roll` in a submitted action is accepted only when
  `trusted_rolls=True`, which replays use.
* **Helper methods:** `legal_actions()` lists every legal action at the current decision
  point. Moves use the cheapest route, and combats are listed one at a time as
  attacker subsets. `snapshot()` returns the state as JSON-ready data. `submit_json()`
  takes JSON (one action or a list) and returns JSON, with errors as `{"ok": false}`.
* **Game records:** `to_record()` writes a PGN-like record, one line per phase. Each
  resolve is annotated with its roll and result, and forced choices appear in
  parentheses as comments. `Match.from_record()` replays a record and checks every
  recorded result against the engine.

```
[Pack "The Drive on Metz"]
[Options ""]
1 US move | 2/5-0106-0206-0307 10/5-0108-0207-0307-0407 CCR/7-0110-0209-0309-0408 11/5-0110-0209-0309-0409 CCB/7-0110-0209-0310-0410-0510 .
1 US combat | CCB/7+CCR/7+11/5>0509;10/5>0507 !0507#2:- !0509#1:D2 (<Fhnjkr/462-0608-0607) =11/5-0509-0608 .
```

Ids may only use `A-Z a-z 0-9 _ /`, so they can't clash with the notation's
punctuation. The pack loader enforces this.

## Playing in the browser (`hexwar/play`)

```
python -m hexwar.play                              # new game; opens http://127.0.0.1:8765/
python -m hexwar.play --option division_command --option tactical_withdrawal --seed 7
python -m hexwar.play --resume saves/game-20261212-204200.txt
python -m hexwar.play --position "drive_on_metz 3 DE move u:..."
```

This is a hotseat game: both factions play from the same screen. A small server, using
only the standard library, holds the game, and the page sends notation tokens to it.

* **Movement:** units that can still move have a dashed outline. Click one and its
  legal hexes light up with their MF cost. Hovering a hex previews the route, and
  clicking moves the unit by the cheapest route. To choose the path yourself, click
  **Exact route**, click the hexes in order, then click **Move along route**.
  Map-edge exits appear as round buttons. A unit with several modes (`airdrop`,
  `rail`) gets a mode button.
* **Combat:** click a red-outlined enemy unit to target it, then click your eligible
  units (green outline) to add them. Supporting units have a purple outline. The odds
  preview shows the column, the strength difference and the shifts. Click **Declare**
  for each combat, then **Resolve** them in any order. The server rolls the die, and
  the first resolve closes declarations.
* **Decisions:** retreat, advance and stacking choices appear as numbered buttons for
  the faction that must choose. The numbers match the purple markers on the map, and
  keys 1–9 also work.
* **Saving and loading:**
  * Every game autosaves after each action to its own `saves/autosave-<time>.txt`, and
    the 10 newest autosaves are kept. **Save** writes a named `saves/game-<time>.txt`.
  * **Load** lists the saved games, newest first, showing where each one stands. You
    can also open a record file, or paste a record or a position string.
  * Loaded games continue with fresh dice and the action log rebuilt from the record.
    A record from a different pack is refused.
  * `--resume <file>` does the same from the command line.
  * `--no-autosave` turns autosave off.
* **Other controls:** **End phase**. **Undo** takes back any action except a die roll;
  the dice sequence carries on, so undoing doesn't give a re-roll. **Record** downloads the record and **Replay** opens it in the
  replay viewer. **New game** lets you pick optional rules and a seed. There are also
  layer toggles, a box for typing any notation token, and the current position string.

## Positions (`position.py`)

A position is one line, modelled on chess's FEN. It holds *all* dynamic state, so a
game can resume after any action, including in the middle of a combat that's waiting
on a retreat or advance decision.

```
drive_on_metz 1 US combat u:...,CCB/7@0510*,Fhnjkr/462@0607!,...,502/101=unused
  c:US=0106,0108,...;DE=0403,... x:- s:- m:- o:-
  d:CCB/7+CCR/7+11/5>Fhnjkr/462@0509!,10/5>1010/462@0507!
  p:def=Fhnjkr/462,roll=1,code=D2,col=4,at=1.0,org=...,ret=Fhnjkr/462:0608-0607,elim=,adv= f:-
```

The header is `pack turn faction phase`, followed by these fields:

| Field | Holds |
|---|---|
| `u:` | Units as `id@node`, or `id=status` when off the board. Flags: `'` moved, `*` committed to combat, `!` attacked as defender. |
| `c:` | Control, listed by faction. |
| `x:` | Exits as `unit>sink@turn`. |
| `s:` | Scoring streak counts (`L` = latched). |
| `m:` | Uses of movement modes that have a per-turn capacity. |
| `o:` | Optional rules in use. |
| `d:` | Declared combats (`!` = resolved). |
| `p:` | The combat in progress (only while a decision is pending). |
| `f:` | Flags: `over`, `stk`. |

Combat resolution keeps its progress as plain data (`CombatProgress`), which is what
makes a pending decision resumable. Use `Match.position()` to write a position and
`Match.from_position()` to resume from one. A record that starts from a position
carries a `[Position "..."]` header. The tests round-trip the position at every action
of random games, including pending decisions.

## Seeing the game (`hexwar/render`)

* **HTML replay viewer:** `python -m hexwar.render.viewer game.txt viewer.html`
  builds one self-contained file.
  * Step through with ◀ ▶, the slider, or the arrow, Home and End keys. The side panel
    shows each step's action token, its events, any pending decision with its options,
    the scores, off-map units and the position string (with copy buttons).
  * Layer toggles: control, ZOC for each faction, declared combats (with CRT column),
    the last action (move / retreat / advance arrows, combat result, eliminations),
    decision options, and legal moves.
  * Tools: click a unit to see its legal destinations with MF cost; click a hex to see
    hop distance (what the retreat "away" rules use); or click a hex to see one
    mode's step costs written on each hexside.
  * `examples/make_demo.py` plays the Fig. 4–9 opening, then random legal moves to the
    end, and writes `demo_record.txt` and `demo_viewer.html`.
* **SVG:** `render_svg(match, "board.svg", layers=(...))` writes one picture.
  Rivers sit on the exact shared hexside, and roads run centre to centre through
  hexsides, so a hexside without a road is visibly unconnected. Colours, glyphs and
  NATO symbols come from the pack's `render` section.
* **Text:** `render_text(match, zoc="DE")` prints a staggered two-line-per-hex grid for
  terminals and logs. Hexside features don't fit in a character grid, so use the SVG
  for rivers and roads.

## Drive on Metz rule decisions

* The retreat "away" rule is `origin_strict` + `opponents_nondecreasing`. The stricter
  "farther from every attacker" rule rejects the rulebook's own Fig. 9 retreat
  (0509→0608→0607), because 0607 is no farther from the attacker in 0408 than 0608 is.
* Thionville is worth 10 VP (from the score chart), and ΔVP 1–4 is labelled
  "Insignificant".
* The east-of-Moselle streak is checked at the end of each full turn and latches once
  reached.
* For withdrawal, the rulebook's East/West wording is read as "not toward the enemy's
  side" (`advance_axis`).
* Exiting from 0904 (Fig. 5) costs 4 MF as shown. The engine also finds a 3 MF route
  that passes through the friendly unit in 0905 and leaves by road. That route is legal
  under the pass-through rule.

* The road 0309–0409 is inferred. The Fig. 4 text sends both 11/5 and CCR to 0408,
  but Fig. 7 has 11/5 attacking 0509. That road gives 11/5 exactly 4 MF to 0409 and
  leaves every other Fig. 4 cost unchanged.

## Map format: roads and rivers are polylines

```json
"roads": {
  "A": ["0607-0708-0707", "0708-0807-0907"],
  "B": ["0709-0708-0808-0908"],
  "C": ["0001-0101-0200"]
},
"road_junctions": [],
"rivers": {
  "Moselle": [["0608|0708", "0607|0708", "0607|0707"]]
}
```

* **Roads** are named networks. Each polyline is a walk through adjacent hexes,
  written as a dash string or a list. Within one network, every hex it touches is a
  junction, so a branch is just another polyline starting on it. Networks that pass
  through the same hex are *not* connected (A and B in 0708) unless the hex is listed
  in `road_junctions` (`["0405", "A", "C"]`).
* **Road ends off the map:** a road may start or end in the one-hex ring of off-map
  hexes (col 00/10, row 00/12). That says exactly which hexside it leaves by, and it
  marks that map-edge exit or box entry as a road.
* **Rivers** are chains of hexsides `a|b`, where each hexside must meet the next at a
  corner. A river with tributaries is several chains under one name. Edges get the
  tags `river` and `river:<name>`.
* **Movement cost** is still per hexside: crossing a road hexside costs 1 MF, which
  matches Fig. 4. Networks matter for drawing, and are there for future rules that
  follow a road (continuity, supply).
* **Old format and converter:** the old format (`overlays.road`, `road_entries`,
  `road_exits`, river `hexsides`) still loads. To convert a file, run
  `python -m hexwar.tools.migrate_map packs/<pack>.json`. It rewrites the file in
  place and keeps a `.bak` copy. Each connected group of old roads becomes one
  network, and the converter lists every hex where 3 or more road hexsides meet, so you
  can split roads that only cross.

## Towns, fortifications and the map key

* **Towns:** a hex with the `town` feature gets an urban tint over its terrain, plus
  building blocks in its two upper corners, so they stay visible when a counter sits on
  the hex. If the hex has a `"name"`, it's printed along the bottom edge
  (`"0701": {"features": ["town"], "name": "Thionville"}`).
* **Fortifications:** `fortified` is drawn as a sawtooth ring just inside the hex edge.
* **Objectives:** a gold dashed inner outline. Their name shows in gold if the hex
  has no `"name"` of its own.
* **Key:** a key in the right-hand margin lists terrain with MF costs, town,
  fortified, objective, river and road.
* **Colours:** set in `render.features` (`tint`, `tint_opacity`, `ink`).

## Map status

`packs/drive_on_metz.json` → `map` is **partial**. Geometry (even-q, 0101–0911),
objectives, the German reinforcement box and the map-edge sinks are complete. Terrain,
roads and rivers contain only what Figs. 4–9 pin down. Every other hex is clear, and the
`east_of_moselle` region is empty. The US box entry hexes are approximate. This all needs
a hand pass against the printed map.

## Extending (see `tests/test_extensions.py`)

Each of these is pure data, with no engine changes:

* **Water hexes**: terrain with `move_cost: null`. Foot cannot enter (the masks mark it
  impassable). A `naval` mode can. A road overlay works as a causeway. Whether ZOC
  reaches over water is set by `zoc.blocked_by`.
* **Rail**: a `rail` overlay layer (its edges may join hexes that aren't adjacent), a mode
  with `budget: unlimited`, `zoc_enter: forbidden`, `requires`, and `capacity_per_turn`.
* **Artillery**: a unit type with a `support` capability (`range: 3`,
  `takes_results: false`, `may_advance: false`) and `exerts_zoc: false`.
