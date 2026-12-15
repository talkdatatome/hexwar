"""Browser play: the session logic and the HTTP API."""
import json
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

import pytest

from hexwar import IllegalAction
from hexwar.play.server import Handler, Session

FIG4 = ["2/5-0307", "10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510"]


@pytest.fixture
def session(figmap, tmp_path):
    return Session(figmap, seed=3, save_dir=tmp_path)


def test_state_is_json_and_lists_moves(session):
    st = session.state()
    json.dumps(st)
    assert st["status"]["phase"] == "move"
    assert st["moves"]["CCB/7"]["foot"]["0510"]["cost"] == 7
    assert st["moves"]["CCB/7"]["foot"]["0510"]["path"][0] == "US_S"
    assert st["canEnd"] and not st["canUndo"]


def test_combat_options_and_odds(session):
    for tok in FIG4 + ["."]:
        session.submit(tok)
    opts = session.state()["combat"]
    assert set(opts["Fhnjkr/462"]["attackers"]) == {"CCB/7", "CCR/7", "11/5"}
    assert session.odds(["CCB/7", "CCR/7", "11/5"], [], "Fhnjkr/462")["label"] == "+4,+5"
    session.submit("CCB/7+CCR/7+11/5>Fhnjkr/462")
    st = session.state()
    assert "Fhnjkr/462" not in st["combat"] and st["declared"][0]["label"] == "+4,+5"
    assert not st["canEnd"]                       # declared combat still unresolved


def test_undo_takes_back_moves_but_not_dice(session):
    session.submit("2/5-0307")
    session.submit("10/5-0407")
    session.undo()
    st = session.state()
    assert st["units"]["10/5"]["loc"] == "US_S" and st["units"]["2/5"]["loc"] == "0307"
    for tok in ["10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510", ".",
                "10/5>1010/462", "!1010/462"]:
        session.submit(tok)
    with pytest.raises(IllegalAction, match="can't be undone"):
        session.undo()


def test_undo_keeps_dice_stream(figmap, tmp_path):
    a = Session(figmap, seed=5, save_dir=tmp_path)
    b = Session(figmap, seed=5, save_dir=tmp_path)
    for s in (a, b):
        for tok in FIG4 + ["."]:
            s.submit(tok)
    a.submit("10/5>1010/462")
    a.undo()                                    # undo the declaration, not a roll
    for s in (a, b):
        s.submit("10/5>1010/462")
        s.submit("!1010/462")
    roll_a = next(t for t in reversed(a.match.main_tokens()) if t.startswith("!"))
    roll_b = next(t for t in reversed(b.match.main_tokens()) if t.startswith("!"))
    assert roll_a == roll_b                      # same seed, same roll despite the undo


def test_save_and_new_game(session):
    session.submit("2/5-0307")
    p = session.save()
    assert p.exists() and "2/5-0106-0206-0307" in p.read_text()
    session.new_game(options=["division_command"], seed=1)
    st = session.state()
    assert st["options"] == ["division_command"] and st["log"] == []


@pytest.fixture
def server(session):
    Handler.session = session
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_http_api(server):
    with urllib.request.urlopen(server + "/") as r:
        html = r.read().decode()
    assert "<svg id=\"board\"" in html and "const S = {" in html
    code, j = _post(server + "/api/submit", {"action": "2/5-0307"})
    assert code == 200 and j["state"]["units"]["2/5"]["loc"] == "0307"
    code, j = _post(server + "/api/submit", {"action": {"type": "move", "unit": "10/5", "to": "0999"}})
    assert code == 400 and not j["ok"] and "state" in j
    code, j = _post(server + "/api/undo", {})
    assert code == 200 and j["state"]["units"]["2/5"]["loc"] == "US_C"
    with urllib.request.urlopen(server + "/api/record") as r:
        assert r.read().decode().startswith('[Pack "The Drive on Metz"]')
    with urllib.request.urlopen(server + "/replay") as r:
        assert b"const DATA" in r.read()


def test_autosave_list_and_load(session):
    for tok in FIG4:
        session.submit(tok)
    auto = session.autosave_path
    assert auto.exists() and "CCB/7-" in auto.read_text()
    named = session.save()
    session.new_game()
    assert session.state()["units"]["CCB/7"]["loc"] == "US_S"
    assert auto.exists() and "CCB/7-" in auto.read_text()   # the old game's autosave survives
    names = [s["name"] for s in session.list_saves()]
    assert named.name in names and auto.name in names
    assert session.list_saves()[0]["where"]
    session.load_saved(named.name)
    st = session.state()
    assert st["units"]["CCB/7"]["loc"] == "0510" and st["status"]["phase"] == "move"
    assert [e["token"] for e in st["log"]][:1] == ["2/5-0106-0206-0307"]
    session.submit(".")                         # play on from the loaded game
    assert session.state()["status"]["phase"] == "combat"


def test_load_rejects_bad_input(session):
    with pytest.raises(ValueError):
        session.load_saved("../etc/passwd")
    with pytest.raises(ValueError):
        session.load_record('[Pack "Some Other Game"]\n1 US move | .\n')
    pos = session.match.position()
    session.submit("2/5-0307")
    session.load_position(pos)
    assert session.state()["units"]["2/5"]["loc"] == "US_C"


def test_http_load(server, session):
    _post(server + "/api/submit", {"action": "2/5-0307"})
    rec = session.match.to_record()
    _post(server + "/api/new", {})
    code, j = _post(server + "/api/load", {"record": rec})
    assert code == 200 and j["state"]["units"]["2/5"]["loc"] == "0307"
    with urllib.request.urlopen(server + "/api/saves") as r:
        saves = json.load(r)["saves"]
    assert any(s["auto"] for s in saves)
    code, j = _post(server + "/api/load", {"name": "nope.txt"})
    assert code == 400 and "no saved game" in j["error"]


def test_autosaves_are_pruned(session):
    session.KEEP_AUTOSAVES = 3
    for _ in range(6):
        session.new_game()
        session.submit("2/5-0307")
    assert len(list(session.save_dir.glob("autosave-*.txt"))) == 3
