# SPDX-License-Identifier: GPL-2.0-or-later
"""End-to-end check: edit a real save, load it in the real game, compare.

Opt-in (slow, needs Wesnoth and a 1.18 mid-scenario save)::

    BWES_ENGINE_TESTS=1 uv run pytest tests/test_engine.py -v

The game runs headless (SDL offscreen driver) with a private userdata
folder, so your own configuration and saves are never touched. A Lua
``preload`` event added to the *test copy* prints every side-1 unit as the
engine sees it after loading.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from bwes_editor.gamedata import cache_root, find_installs, load_game_data
from bwes_editor.model import Save, SaveKind
from bwes_editor.wml import Attribute, Part, PartKind, Tag, write_document

pytestmark = pytest.mark.skipif(
    os.environ.get("BWES_ENGINE_TESTS") != "1", reason="set BWES_ENGINE_TESTS=1 to run"
)

LUA_DUMP = r"""
local function dump(u, where)
  std_print(string.format("ENGINE|%s|%s|%s|%d|%d|%d|%d|%d|%d|%d|%s", where, u.id, u.type,
    u.level, u.hitpoints, u.max_hitpoints, u.experience, u.max_experience, u.moves,
    u.max_moves, u.status.poisoned and "poisoned" or "-"))
end
for _, u in ipairs(wesnoth.units.find_on_map{side=1}) do dump(u, "map") end
for _, u in ipairs(wesnoth.units.find_on_recall{side=1}) do dump(u, "recall") end
std_print("ENGINE|SIDE|" .. wesnoth.sides[1].gold .. "|" .. wesnoth.current.turn
  .. "|" .. wesnoth.scenario.turns)
std_print("ENGINE|DONE")
"""


def _mid_save(series: str) -> Path | None:
    for p in sorted(Path.home().glob(f".config/wesnoth-{series}/saves/*.gz"), reverse=True):
        try:
            if Save.load(p).kind is SaveKind.MID:
                return p
        except Exception:  # noqa: BLE001
            continue
    return None


def _run_engine(install, userdata: Path, save_name: str, timeout: float = 240) -> list[str]:
    env = dict(os.environ, SDL_VIDEODRIVER="offscreen", SDL_AUDIODRIVER="dummy")
    cmd = [
        str(install.binary),
        "--userdata-dir",
        str(userdata),
        "--nosound",
        "--noaddons",
        "--no-log-to-file",
        "--load",
        save_name,
    ]
    proc = subprocess.Popen(
        cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    lines, start = [], time.monotonic()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            if line.startswith("ENGINE|"):
                lines.append(line.strip())
                if line.startswith("ENGINE|DONE"):
                    break
            if time.monotonic() - start > timeout:
                break
    finally:
        proc.kill()
        proc.wait()
    return lines


def test_edited_save_loads_in_engine_with_expected_stats(tmp_path):
    installs = find_installs()
    if not installs:
        pytest.skip("no Wesnoth install")
    install = installs[0]
    src = _mid_save(install.series)
    if src is None:
        pytest.skip("no mid-scenario save to test with")

    save = Save.load(src)
    save.attach_gamedata(
        load_game_data(install, campaign_define=save.campaign_define, difficulty=save.difficulty)
    )
    side = save.sides[0]
    side.gold = 4321
    save.turn_limit = (save.turn or 1) + 10
    rng = random.Random(7)
    recall = [u for u in side.units if not u.on_map]
    on_map = [u for u in side.units if u.on_map and not u.is_leader]
    if recall and side.leader and side.leader.on_map:
        recall[0].move_to(*save.free_hex_near(*side.leader.location))
    if on_map:
        u = on_map[0]
        u.set_status("poisoned", True)
        missing = [t for t in u.available_traits() if t.get("id") not in u.trait_ids()]
        if missing:
            u.add_trait(missing[0])
        if u.can_level_up():
            u.level_up()
    side.add_unit(side.units[0].type_id, rng=rng)

    # Test copy only: add the Lua probe, write into a private userdata dir.
    state = save.state
    ev = Tag(
        "event",
        [
            Attribute("first_time_only", [Part("no", PartKind.BARE)]),
            Attribute("name", [Part("preload")]),
        ],
    )
    ev.append(Tag("lua", [Attribute("code", [Part(LUA_DUMP)])]))
    state.append(ev)
    userdata = cache_root() / "engine-test-userdata"  # reused: avoids rebuilding the game cache
    shutil.rmtree(userdata / "saves", ignore_errors=True)
    (userdata / "saves").mkdir(parents=True)
    name = "bwes-engine-test.gz"
    write_document(userdata / "saves" / name, save.doc, save.compression)
    state.remove(ev)

    lines = _run_engine(install, userdata, name)
    assert lines and lines[-1] == "ENGINE|DONE", "engine did not load the save"
    _, gold, turn, turns = lines[-2].split("|")[1:]
    assert (int(gold), int(turns)) == (4321, save.turn_limit)

    ours = {u.id: u for u in side.units}
    engine_units = [ln.split("|")[1:] for ln in lines if ln.split("|")[1] in ("map", "recall")]
    assert len(engine_units) == len(ours)
    for (
        where,
        uid,
        utype,
        level,
        hp,
        max_hp,
        xp,
        max_xp,
        moves,
        max_moves,
        poisoned,
    ) in engine_units:
        u = ours[uid]
        st = u.stats
        assert (where == "map") == u.on_map, uid
        assert utype == u.type_id, uid
        assert [
            int(level),
            int(hp),
            int(max_hp),
            int(xp),
            int(max_xp),
            int(moves),
            int(max_moves),
        ] == [st.level, u.hp, st.max_hp, u.xp, st.max_xp, u.moves, st.max_moves], uid
        assert (poisoned == "poisoned") == bool(u.statuses().get("poisoned")), uid
