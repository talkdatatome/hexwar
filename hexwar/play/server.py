"""Local browser play: a tiny standard-library HTTP server around one Match.

    python -m hexwar.play                       # new game, opens your browser
    python -m hexwar.play --option division_command --seed 7
    python -m hexwar.play --resume saves/game-20261212-2042.txt
    python -m hexwar.play --position "drive_on_metz 3 DE move u:..."

Hotseat: both factions play from the same screen. The server keeps the
authoritative game; the page only sends actions (the same compact tokens as
the notation) and draws what the server returns.
"""
from __future__ import annotations

import argparse
import json
import random
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from ..combat import odds as combat_odds
from ..content import load_pack
from ..match import Match
from ..movement import legal_moves
from ..notation import NotationError
from ..render.svg import Renderer
from ..render.viewer import build_viewer
from ..scoring import score, victory
from ..state import IllegalAction
from .page import build_page


def _num(x):
    if x == float("inf"):
        return None
    return int(x) if float(x).is_integer() else x


class Session:
    """One game being played, plus what the page needs to draw it."""

    def __init__(self, content, options=None, seed=None, match: Match | None = None,
                 save_dir="saves", autosave=True):
        self.content = content
        self.save_dir = Path(save_dir)
        self.autosave_on = autosave
        self.set_match(match or Match(content, options=options, seed=seed))

    def set_match(self, m: Match, new_game: bool = True):
        if new_game:
            self._new_autosave_path()
        self.match = m
        self.renderer = Renderer(m.state)
        self.last_events: list = []
        self.prev_locs: dict = {}
        if not hasattr(self, "log"):
            self.log: list = []

    # -------------------------------------------------------------- actions
    def submit(self, action):
        st = self.match.state
        prev = {u.id: u.loc for u in st.units.values()}
        before = (st.turn, st.faction, st.phase)
        res = self.match.submit(action)
        self.last_events, self.prev_locs = res["events"], prev
        self.log.append({"turn": before[0], "faction": before[1], "phase": before[2],
                         "token": res["played"], "events": res["events"]})
        self.autosave()
        return res

    def undo(self):
        self.set_match(self.match.undo(), new_game=False)
        if self.log:
            self.log.pop()
        self.autosave()

    def new_game(self, options=None, seed=None):
        self.log = []
        self.set_match(Match(self.content, options=options, seed=seed))
        self.autosave()

    def odds(self, attackers, support, target):
        o = combat_odds(self.match.state, attackers, target, support)
        return {"label": o.label, "attack": o.attack, "defense": o.defense, "raw_diff": o.raw_diff,
                "left": o.left, "right": o.right}

    def save(self) -> Path:
        self.save_dir.mkdir(parents=True, exist_ok=True)
        p = self.save_dir / f"game-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        p.write_text(self.match.to_record())
        return p

    KEEP_AUTOSAVES = 10

    def autosave(self):
        """Each game has its own autosave file, rewritten after every action.
        Only the newest KEEP_AUTOSAVES autosave files are kept."""
        if not self.autosave_on or (not self.match.record and self.match.start_position is None):
            return   # nothing played yet: don't crowd out real autosaves
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.autosave_path.write_text(self.match.to_record())
        autos = sorted(self.save_dir.glob("autosave-*.txt"), key=lambda q: q.stat().st_mtime, reverse=True)
        for old in autos[self.KEEP_AUTOSAVES:]:
            old.unlink(missing_ok=True)

    def _new_autosave_path(self):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        p = self.save_dir / f"autosave-{stamp}.txt"
        n = 1
        while p.exists():
            n += 1
            p = self.save_dir / f"autosave-{stamp}-{n}.txt"
        self.autosave_path = p

    def list_saves(self) -> list[dict]:
        """Saved records in the save folder, newest first, with where each game stands."""
        if not self.save_dir.is_dir():
            return []
        out = []
        for p in sorted(self.save_dir.glob("*.txt"), key=lambda q: q.stat().st_mtime, reverse=True):
            text = p.read_text(errors="replace")
            lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("[")]
            where = lines[-1].split("|")[0].strip() if lines else "start"
            pack = next((ln.split('"')[1] for ln in text.splitlines() if ln.startswith("[Pack ")), "")
            out.append({"name": p.name, "auto": p.name.startswith("autosave-"), "where": where, "pack": pack, "actions": sum(len(ln.split("|", 1)[-1].split()) for ln in lines),
                        "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))})
        return out

    def load_record(self, text: str):
        pack = next((ln.split('"')[1] for ln in text.splitlines() if ln.startswith("[Pack ")), None)
        if pack is not None and pack != self.content.name:
            raise ValueError(f"record is for {pack!r}, not {self.content.name!r}")
        m = Match.from_record(text, self.content)
        self._adopt(m)

    def load_position(self, text: str):
        self._adopt(Match.from_position(self.content, text.strip()))

    def load_saved(self, name: str):
        p = self.save_dir / name
        if Path(name).name != name or p.suffix != ".txt" or not p.is_file():
            raise ValueError(f"no saved game called {name!r}")
        self.load_record(p.read_text())

    def _adopt(self, m: Match):
        """Continue a loaded game: fresh dice from here on, log rebuilt from its record."""
        m.trusted_rolls = False
        m.rng, m.seed = random.Random(), None
        self.log = [{"turn": t, "faction": f, "phase": ph, "token": tok, "events": []}
                    for t, f, ph, tok in m.record if not tok.startswith("(")]
        self.set_match(m)
        self.autosave()

    # ---------------------------------------------------------------- view
    def static(self) -> dict:
        r = self.renderer
        content = self.content
        return {
            "centers": {k: [round(x, 1), round(y, 1)] for k, (x, y) in r.lay.centers.items()},
            "size": r.lay.size,
            "kinds": {k: n.kind for k, n in self.match.state.board.nodes.items()},
            "factions": {f: {"accent": c["accent"], "fill": c["fill"]} for f, c in r.fac.items()},
            "options": content.options,
            "packName": content.name,
            "unitModes": {uid: list(content.unit_types[d.type].modes) for uid, d in content.units.items()},
        }

    def state(self) -> dict:
        m, st = self.match, self.match.state
        layers = self.renderer.dynamic_layers(m, self.last_events, self.prev_locs, moves=False)
        units = {u.id: {"faction": u.faction, "type": u.type, "cf": u.cf, "mf": u.mf, "loc": u.loc,
                        "status": u.status, "moved": u.id in st.moved, "attacked": u.id in st.attacked}
                 for u in st.units.values()}
        moves = {}
        if st.phase == "move" and not (m.pending or m.stacking or st.over):
            for u in st.units.values():
                if u.faction != st.faction or u.status not in ("map", "box") or u.id in st.moved:
                    continue
                entry = {}
                for mode in st.utype(u).modes:
                    routes = legal_moves(st, u.id, mode)
                    if routes:
                        entry[mode] = {d: {"cost": _num(r.cost), "path": r.path} for d, r in routes.items()}
                if entry:
                    moves[u.id] = entry
        declared = []
        for c in m.declared:
            declared.append({"attackers": c["attackers"], "support": c["support"], "defender": c["defender"],
                             "hex": c["hex"], "label": c.get("column_label"),
                             "resolved": c["defender"] in m.resolved})
        tokens = m.main_tokens()
        out = {
            "status": m.status(),
            "layers": layers,
            "units": units,
            "moves": moves,
            "combat": m.combat_options(),
            "declaring": m.declaring,
            "declared": declared,
            "canEnd": m.can_end_phase(),
            "canUndo": bool(tokens) and not tokens[-1].startswith("!"),
            "scores": score(st),
            "position": m.position(),
            "log": self.log[-40:],
            "options": sorted(st.options),
        }
        if st.over:
            v = victory(st)
            out["result"] = {"winner": v.winner, "margin": v.margin, "label": v.label, "scores": v.scores}
        return out


# ------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    session: Session = None  # set by serve()
    page_cache: str = ""

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        s = self.session
        if self.path in ("/", "/index.html"):
            self._send(200, build_page(s), "text/html")
        elif self.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
        elif self.path == "/api/state":
            self._json({"ok": True, "state": s.state()})
        elif self.path == "/api/record":
            self._send(200, s.match.to_record(), "text/plain",
                       {"Content-Disposition": 'attachment; filename="game.txt"'})
        elif self.path == "/api/saves":
            self._json({"ok": True, "saves": s.list_saves(), "folder": str(s.save_dir.resolve())})
        elif self.path == "/replay":
            self._send(200, build_viewer(s.content, s.match.to_record(), f"{s.content.name} replay"),
                       "text/html")
        else:
            self._send(404, json.dumps({"ok": False, "error": "not found"}))

    def do_POST(self):
        s = self.session
        try:
            body = self._body()
            if self.path == "/api/submit":
                res = s.submit(body["action"])
                self._json({"ok": True, "result": res, "state": s.state()})
            elif self.path == "/api/odds":
                self._json({"ok": True, "odds": s.odds(body.get("attackers", []), body.get("support", []),
                                                        body["target"])})
            elif self.path == "/api/undo":
                s.undo()
                self._json({"ok": True, "state": s.state()})
            elif self.path == "/api/new":
                s.new_game(body.get("options"), body.get("seed"))
                self._json({"ok": True, "state": s.state()})
            elif self.path == "/api/load":
                if "name" in body:
                    s.load_saved(body["name"])
                elif "record" in body:
                    s.load_record(body["record"])
                elif "position" in body:
                    s.load_position(body["position"])
                else:
                    raise ValueError("send name, record or position")
                self._json({"ok": True, "state": s.state()})
            elif self.path == "/api/save":
                p = s.save()
                self._json({"ok": True, "path": str(p.resolve())})
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except (IllegalAction, NotationError, KeyError, ValueError, IndexError) as e:
            msg = str(e) if not isinstance(e, KeyError) else f"missing field {e}"
            self._json({"ok": False, "error": msg, "state": s.state()}, 400)


def serve(session: Session, host="127.0.0.1", port=8765, open_browser=True):
    Handler.session = session
    httpd = HTTPServer((host, port), Handler)
    url = f"http://{host}:{httpd.server_address[1]}/"
    print(f"Playing {session.content.name} at {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped; save from the page next time to keep the game")
    finally:
        httpd.server_close()
    return httpd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m hexwar.play", description="Play a hexwar game in your browser.")
    ap.add_argument("--pack", default="drive_on_metz")
    ap.add_argument("--option", action="append", default=None, help="optional rule to enable (repeatable)")
    ap.add_argument("--seed", type=int, default=None, help="dice seed (omit for random)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--resume", help="game record to continue from")
    g.add_argument("--position", help="position string to start from")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--saves", default="saves", help="folder for saved records")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-autosave", action="store_true", help="don't write saves/autosave.txt after each action")
    a = ap.parse_args(argv)
    content = load_pack(a.pack)
    match = None
    if a.resume:
        match = Match.from_record(Path(a.resume).read_text(), content)
    elif a.position:
        match = Match.from_position(content, a.position)
    if match is not None:
        match.trusted_rolls = False
        if a.seed is not None:
            import random
            match.rng, match.seed = random.Random(a.seed), a.seed
    session = Session(content, options=a.option, seed=a.seed, match=match, save_dir=a.saves,
                      autosave=not a.no_autosave)
    serve(session, a.host, a.port, not a.no_browser)
