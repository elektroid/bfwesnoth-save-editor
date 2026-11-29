# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path

import pytest

from bwes_editor.gamedata import (
    ColorRange,
    TeamColors,
    find_installs,
    inherit_from,
    load_game_data,
    parse_image_path,
    recolor_range,
    split_code,
)
from bwes_editor.model import Save
from bwes_editor.model.stats import compute_stats
from bwes_editor.wml import parse


def test_merge_semantics_match_config_merge_with():
    base = parse(
        "[t]\n\ta=1\n\tb=1\n\t[x]\n\t\tk=1\n\t[/x]\n\t[x]\n\t\tk=2\n\t[/x]\n[/t]\n"
    ).root.first("t")
    derived = parse("[t]\n\tb=2\n\t[x]\n\t\tk=9\n\t[/x]\n\t[y]\n\t[/y]\n[/t]\n").root.first("t")
    merged = inherit_from(derived, base)
    assert (merged.get("a"), merged.get("b")) == ("1", "2")
    assert [x.get("k") for x in merged.tags("x")] == ["9", "2"]  # pairwise by index
    assert merged.first("y") is not None


def test_recolor_range_maps_reference_color_exactly():
    rng = ColorRange(mid=(255, 0, 0), max=(255, 255, 255), min=(0, 0, 0), rep=(255, 0, 0))
    m = recolor_range(rng, [(244, 154, 193), (63, 0, 22)])
    assert m[(244, 154, 193)] == (255, 0, 0)
    assert m[(63, 0, 22)][1:] == (0, 0)


def test_team_colors_side_defaults():
    tc = TeamColors()
    assert tc.side_color_id(2) == "blue"
    assert tc.side_color_id(1, "teal") == "teal"


def test_image_path_functions():
    spec = parse_image_path("units/x.png~RC(magenta>red)~CROP(1,2,3,4)")
    assert spec.path == "units/x.png"
    assert spec.recolors == (("magenta", "red"),)


def test_split_terrain_code():
    assert split_code("1 Ke^Xo") == ("1", "Ke", "^Xo")
    assert split_code("Gg") == ("", "Gg", "")


# ---- against the real installed game (skipped without one) --------------

INSTALLS = find_installs()
needs_game = pytest.mark.skipif(not INSTALLS, reason="no Wesnoth install found")


@needs_game
def test_real_data_loads_campaign_units():
    gd = load_game_data(
        INSTALLS[0], campaign_define="CAMPAIGN_EASTERN_INVASION", difficulty="NORMAL"
    )
    assert gd.units.get("White Mage") is not None
    assert "loyal" in gd.units.known_traits
    assert gd.images.resolve("units/human-magi/white-mage.png") is not None


def _saves_of_series(series: str) -> list[Path]:
    return sorted(Path.home().glob(f".config/wesnoth-{series}/saves/*.gz"))


@needs_game
@pytest.mark.parametrize(
    "path", _saves_of_series(INSTALLS[0].series if INSTALLS else "none"), ids=lambda p: p.name
)
def test_computed_stats_match_values_the_engine_wrote(path):
    """Where a save records max HP/XP/moves/level/attacks, our computation must agree."""
    if not path.exists():
        pytest.skip("the game removed this save (autosave rotation) during the run")
    s = Save.load(path)
    gd = load_game_data(INSTALLS[0], campaign_define=s.campaign_define, difficulty=s.difficulty)
    checked = 0
    for u in s.root.walk(lambda t: t.name == "unit" and t.get("type") and t.get("hitpoints")):
        st = compute_stats(u, gd.units, s.experience_modifier, use_overrides=False)
        if st.type is None:
            continue
        for attr, val in (
            ("max_hitpoints", st.max_hp),
            ("max_experience", st.max_xp),
            ("max_moves", st.max_moves),
            ("level", st.level),
        ):
            if (saved := u.get_int(attr)) is not None:
                assert saved == val, f"{u.get('id')} {attr}"
                checked += 1
        if saved_attacks := u.tags("attack"):
            assert [
                (a.get("name"), a.get_int("damage"), a.get_int("number")) for a in saved_attacks
            ] == [(a.name, a.damage, a.number) for a in st.attacks], u.get("id")
    if not checked:
        pytest.skip("no recorded stats in this save")


def test_ui_text_strips_translation_context():
    from bwes_editor.gamedata import ui_text

    assert ui_text("female^Mage") == "Mage"
    assert ui_text("race+female^Dwarf") == "Dwarf"
    assert ui_text("Spearman") == "Spearman"
    assert ui_text(None) == ""


def test_race_names_from_grammar_and_lists():
    import random

    from bwes_editor.gamedata import Race

    grammar = (
        '[race]\n\tid=dwarf\n\tmale_name=_"race^Dwarf"\n\tname_generator=_"\n'
        'main={prefix}{suffix}\nprefix=Dur|Bar\nsuffix=in|ok\n"\n[/race]\n'
    )
    dwarf = Race.from_tag(parse(grammar).root.first("race"))
    assert dwarf.name == "Dwarf"
    names = {dwarf.random_name("male", random.Random(i)) for i in range(40)}
    assert names <= {"Durin", "Durok", "Barin", "Barok"} and len(names) > 1
    assert dwarf.random_name("female", random.Random(0)) in names  # falls back to name_generator

    listed = Race.from_tag(parse('[race]\n\tid=x\n\tnames="Ann,Bo"\n[/race]\n').root.first("race"))
    assert listed.random_name("female", random.Random(0)) in {"Ann", "Bo"}
    nameless = Race.from_tag(parse("[race]\n\tid=undead\n[/race]\n").root.first("race"))
    assert nameless.random_name("male", random.Random(0)) == ""
