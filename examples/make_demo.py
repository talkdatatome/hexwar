"""Play the rulebook's Fig. 4-9 opening, then random legal play to the end,
and write the record plus an HTML replay viewer.

    python examples/make_demo.py [seed]
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hexwar import Match, load_pack, notation as nt  # noqa: E402
from hexwar.state import IllegalAction  # noqa: E402,F401
from hexwar.render import write_viewer  # noqa: E402

OPENING = ["2/5-0307", "10/5-0407", "CCR/7-0110-0209-0309-0408", "11/5-0409", "CCB/7-0510", ".",
           "CCB/7+CCR/7+11/5>0509;10/5>0507", "!0507#2", "!0509#1", "=11/5-0509-0608", "."]


def main(seed=7):
    content = load_pack("drive_on_metz")
    m = Match(content, seed=seed, trusted_rolls=True)
    for tok in OPENING:      # the rulebook opening; stops early if the map doesn't allow a move
        try:
            m.submit(tok)
        except Exception as e:
            print(f"opening stopped at {tok}: {e}")
            break
    m.trusted_rolls = False
    rng = random.Random(seed)
    while not m.state.over:
        acts = m.legal_actions()
        non_end = [a for a in acts if not isinstance(a, nt.End)]
        m.submit(rng.choice(non_end) if non_end and rng.random() < 0.9 else rng.choice(acts))
    out = Path(__file__).parent
    (out / "demo_record.txt").write_text(m.to_record())
    write_viewer(content, m.to_record(), out / "demo_viewer.html", "Drive on Metz — demo replay")
    print(m.snapshot()["result"])


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
