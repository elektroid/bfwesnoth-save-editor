# SPDX-License-Identifier: GPL-2.0-or-later
import random

import pytest

from bwes_editor.model import ReadOnlyError, Save, SaveKind, apply_modifier, detect_kind
from bwes_editor.model.stats import compute_stats, div100rounded
from bwes_editor.saves import write_save
from bwes_editor.wml import parse, read_document


def units(save):
    return {u.id: u for u in save.sides[0].units}


@pytest.mark.parametrize(
    ("number", "amount", "minimum", "expected"),
    [
        (44, "-5%", 0, 42),  # 44 - 2.2 -> -2
        (59, "-5%", 0, 56),  # -2.95 rounds away from zero to -3
        (42, "-20%", 1, 34),
        (5, "+1", 1, 6),
        (1, "-3", 1, 1),  # minimum applies
        (10, "20%", 0, 12),
    ],
)
def test_apply_modifier_matches_engine_rounding(number, amount, minimum, expected):
    assert apply_modifier(number, amount, minimum) == expected


def test_div100rounded():
    assert div100rounded(250) == 3
    assert div100rounded(-250) == -3
    assert div100rounded(-249) == -2


def test_detect_kind():
    assert detect_kind(parse("[snapshot]\n[side]\n[/side]\n[/snapshot]\n").root) is SaveKind.MID
    assert (
        detect_kind(parse("[replay]\n[command]\n[/command]\n[/replay]\n").root) is SaveKind.REPLAY
    )
    assert (
        detect_kind(parse("[carryover_sides_start]\n[/carryover_sides_start]\n").root)
        is SaveKind.START
    )
    assert detect_kind(parse('a="b"\n').root) is SaveKind.UNKNOWN


def test_stats_from_type_traits_and_overrides(save):
    hero = units(save)["Hero"]
    st = hero.stats
    assert (st.level, st.max_hp, st.max_xp, st.max_moves) == (1, 37, 42, 5)
    assert [(a.name, a.damage, a.number) for a in st.attacks] == [
        ("spear", 8, 3),
        ("javelin", 6, 1),
    ]
    assert st.overrides == {"max_hitpoints": 37}


def test_per_level_effects_and_percentages(save, units_db):
    u = units(save)["Spearman-2"]
    u.add_trait(units_db.known_traits["resilient"])
    u.add_trait(units_db.known_traits["quick"])
    # 36 + 4 + 1*L1 = 41, then quick -5% -> 41 - 2 = 39
    assert u.stats.max_hp == 39
    assert u.stats.max_moves == 6


def test_basic_edits(save):
    side = save.sides[0]
    side.gold = 5000
    save.turn = 7
    save.turn_limit = None
    hero = units(save)["Hero"]
    hero.hp = 10
    hero.name = "Renamed"
    hero.set_status("poisoned", True)
    assert save.dirty
    assert side.tag.get("gold") == "5000"
    assert save.state.get("turn_at") == "7"
    assert save.state.get("turns") == "-1"
    assert save.turn_limit is None
    assert hero.statuses() == {"poisoned": True}
    hero.set_status("poisoned", False)
    assert hero.statuses() == {}


def test_trait_change_drops_redundant_override_keeps_genuine(save, units_db):
    hero = units(save)["Hero"]
    hero.add_trait(units_db.known_traits["resilient"])
    # max_hitpoints=37 equalled the computed value, so it must not mask resilient
    assert hero.tag.get("max_hitpoints") is None
    assert hero.stats.max_hp == 37 + 5
    hero.set_max_override("max_hitpoints", 99)
    hero.remove_trait("resilient")
    assert hero.stats.max_hp == 99  # a genuine override survives


def test_full_hp_unit_stays_full_after_trait_change(save, units_db):
    hero = units(save)["Hero"]
    hero.hp = hero.stats.max_hp
    hero.add_trait(units_db.known_traits["resilient"])
    assert hero.hp == hero.stats.max_hp


def test_level_up_keeps_xp_overflow_and_strips_old_type(save):
    u = units(save)["Spearman-2"]
    u.tag.set("cost", 14)
    u.tag.set("usage", "fighter")
    u.xp = 50
    msg = u.level_up("Pikeman")
    assert "Pikeman" in msg
    assert u.type_id == "Pikeman"
    assert u.xp == 8  # 50 - 42
    assert u.hp == u.stats.max_hp == 55
    assert u.tag.get("cost") is None and u.tag.get("usage") is None
    assert u.tag.get("image") == "units/human-loyalists/pikeman.png"


def test_amla_respects_max_times(save):
    u = units(save)["Spearman-2"]
    u.change_type("Pikeman")
    u.level_up()
    u.level_up()
    assert u.stats.max_hp == 55 + 6
    assert u.stats.max_xp == 137  # 95 -> 114 -> 137 (+20% each, rounded)
    with pytest.raises(ValueError):
        u.level_up()


def test_base_unit_inheritance(units_db):
    jav = units_db.get("Javelineer")
    assert jav.hitpoints == 48  # own value wins
    assert [a.name for a in jav.attacks] == ["spear", "javelin"]  # inherited


def test_add_unit_rolls_traits_and_advances_id(save):
    side = save.sides[0]
    u = side.add_unit("Spearman", rng=random.Random(4))
    assert u.underlying_id == 10
    assert u.id == "Spearman-10"
    assert save.state.get_int("next_underlying_unit_id") == 11
    assert len(u.trait_ids()) == 2
    assert u.hp == u.stats.max_hp
    assert u.name in {"Abel", "Bran", "Cara"}
    assert not u.on_map


def test_map_moves(save):
    hero, other = units(save)["Hero"], units(save)["Spearman-2"]
    assert other.location is None
    with pytest.raises(ValueError, match="occupied"):
        other.move_to(1, 1)
    with pytest.raises(ValueError, match="impassable"):
        other.move_to(2, 2)
    with pytest.raises(ValueError, match="outside"):
        other.move_to(4, 1)
    other.move_to(*save.free_hex_near(*hero.location))
    assert other.location == (2, 1)
    other.move_to_recall()
    assert other.location is None


def test_replays_are_read_only(gamedata):
    s = Save(
        parse(
            "[replay_start]\n[side]\n\tgold=5\n[/side]\n[/replay_start]\n[replay]\n[command]\n[/command]\n[/replay]\n"
        )
    )
    s.attach_gamedata(gamedata)
    assert s.kind is SaveKind.REPLAY and not s.editable
    with pytest.raises(ReadOnlyError):
        s.sides[0].gold = 1


def test_write_save_backs_up_and_round_trips(save, tmp_path):
    first = write_save(save, backup_dir=tmp_path / "bk")
    assert first is None  # nothing existed yet
    save.sides[0].gold = 1
    bk = write_save(save, backup_dir=tmp_path / "bk")
    assert bk is not None and bk.is_file()
    reread = Save.load(save.path)
    assert reread.sides[0].gold == 1
    assert read_document(bk)[0].root.find("snapshot/side").get_int("gold") == 100


def test_stats_without_game_data_fall_back_to_saved_values():
    s = Save(
        parse(
            '[snapshot]\n[side]\n[unit]\n\thitpoints=20\n\tmax_hitpoints=30\n\ttype="X"\n[/unit]\n[/side]\n[/snapshot]\n'
        )
    )
    u = s.sides[0].units[0]
    assert (u.hp, u.stats.max_hp) == (20, 30)
    assert compute_stats(u.tag, None).type is None


def test_hex_distance_and_neighbors_agree():
    from bwes_editor.model.hexgrid import distance, neighbors

    for x, y in [(1, 1), (2, 1), (5, 7), (6, 7)]:
        ns = neighbors(x, y)
        assert len(set(ns)) == 6
        assert all(distance((x, y), n) == 1 for n in ns)
    assert distance((1, 1), (3, 1)) == 2
    assert distance((1, 1), (1, 4)) == 3


def test_sides_alliances_follow_team_name(three_sides):
    player, enemy, ally = three_sides.sides
    assert player.teams == {"good"} and enemy.teams == {"bad"}
    assert [s.relation for s in three_sides.sides] == ["player", "enemy", "ally"]
    assert ally.is_ally_of(player) and not enemy.is_ally_of(player)
    # an empty team_name means the side number; a list puts a side on several teams
    enemy.tag.set("team_name", None)
    assert enemy.teams == {"2"}
    enemy.tag.set("team_name", "bad, good")
    assert enemy.is_ally_of(player) and enemy.relation == "ally"
    for s in three_sides.sides:  # no human side: no point of view
        s.tag.set("controller", "ai")
    assert player.relation == ""


def test_side_colors_without_game_data(three_sides):
    three_sides.attach_gamedata(None)
    player, enemy, ally = three_sides.sides
    assert (enemy.rgb, ally.rgb) == ((0, 0, 255), (0, 255, 0))
    assert player.rgb == (255, 0, 0)  # no color=: side 1 is red
    enemy.tag.set("color", "some_addon_color")
    assert enemy.rgb == (200, 40, 40)
