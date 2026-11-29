# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared fixtures: a tiny synthetic game database and save, no Wesnoth needed."""

from __future__ import annotations

from pathlib import Path

import pytest

from bwes_editor.gamedata import GameData, GameInstall
from bwes_editor.gamedata.units import UnitDatabase
from bwes_editor.model import Save
from bwes_editor.wml import parse

UNITS_WML = """
[units]
	[trait]
		id=strong
		name=_"strong"
		[effect]
			apply_to=attack
			increase_damage=1
			range=melee
		[/effect]
		[effect]
			apply_to=hitpoints
			increase_total=1
		[/effect]
	[/trait]
	[trait]
		id=quick
		name=_"quick"
		[effect]
			apply_to=movement
			increase=1
		[/effect]
		[effect]
			apply_to=hitpoints
			increase_total=-5%
		[/effect]
	[/trait]
	[trait]
		id=resilient
		name=_"resilient"
		[effect]
			apply_to=hitpoints
			increase_total=4
		[/effect]
		[effect]
			apply_to=hitpoints
			increase_total=1
			times=per level
		[/effect]
	[/trait]
	[trait]
		id=intelligent
		name=_"intelligent"
		[effect]
			apply_to=max_experience
			increase=-20%
		[/effect]
	[/trait]
	[race]
		id=human
		name=_"Human"
		num_traits=2
		male_names=Abel,Bran
		female_names=Cara
	[/race]
	[unit_type]
		id=Spearman
		name=_"Spearman"
		race=human
		level=1
		hitpoints=36
		movement=5
		experience=42
		cost=14
		advances_to=Pikeman,Javelineer
		gender=male,female
		image="units/human-loyalists/spearman.png"
		[attack]
			name=spear
			range=melee
			type=pierce
			damage=7
			number=3
		[/attack]
		[attack]
			name=javelin
			range=ranged
			type=pierce
			damage=6
			number=1
		[/attack]
	[/unit_type]
	[unit_type]
		id=Pikeman
		name=_"Pikeman"
		race=human
		level=2
		hitpoints=55
		movement=5
		experience=95
		advances_to=null
		image="units/human-loyalists/pikeman.png"
		[attack]
			name=pike
			range=melee
			type=pierce
			damage=10
			number=3
		[/attack]
		[advancement]
			id=amla_default
			max_times=2
			[effect]
				apply_to=hitpoints
				increase_total=3
				heal_full=yes
			[/effect]
			[effect]
				apply_to=max_experience
				increase=20%
			[/effect]
		[/advancement]
	[/unit_type]
	[unit_type]
		id=Javelineer
		name=_"Javelineer"
		race=human
		level=2
		hitpoints=48
		movement=5
		experience=90
		[base_unit]
			id=Spearman
		[/base_unit]
	[/unit_type]
[/units]
"""

SAVE_WML = """\
version="1.18.7"
campaign="Test_Campaign"
campaign_name="Test Campaign"
difficulty="NORMAL"
label="TC-Field"
version="1.18.7"
[multiplayer]
\texperience_modifier=100
[/multiplayer]
[snapshot]
\tid="01_Field"
\tmap_data="Xu, Xu, Xu, Xu, Xu
Xu, Gg, Gg, Gg, Xu
Xu, Gg, Mm^Xm, Gg, Xu
Xu, Gg, Gg, Gg, Xu
Xu, Xu, Xu, Xu, Xu
"
\tname="Field"
\tnext_underlying_unit_id=10
\tturn_at=3
\tturns=12
\t[side]
\t\tcontroller="human"
\t\tgold=100
\t\tincome=0
\t\tside=1
\t\t[unit]
\t\t\tcanrecruit=yes
\t\t\texperience=10
\t\t\thitpoints=37
\t\t\tid="Hero"
\t\t\tmax_hitpoints=37
\t\t\tmoves=5
\t\t\tname="Hero"
\t\t\tside=1
\t\t\ttype="Spearman"
\t\t\tunderlying_id=1
\t\t\tx=1
\t\t\ty=1
\t\t\t[modifications]
\t\t\t\t[trait]
\t\t\t\t\tid="strong"
\t\t\t\t\t[effect]
\t\t\t\t\t\tapply_to="attack"
\t\t\t\t\t\tincrease_damage=1
\t\t\t\t\t\trange="melee"
\t\t\t\t\t[/effect]
\t\t\t\t\t[effect]
\t\t\t\t\t\tapply_to="hitpoints"
\t\t\t\t\t\tincrease_total=1
\t\t\t\t\t[/effect]
\t\t\t\t[/trait]
\t\t\t[/modifications]
\t\t[/unit]
\t\t[unit]
\t\t\texperience=40
\t\t\thitpoints=20
\t\t\tid="Spearman-2"
\t\t\tname="Bran"
\t\t\tside=1
\t\t\ttype="Spearman"
\t\t\tunderlying_id=2
\t\t[/unit]
\t[/side]
[/snapshot]
[replay_start]
[/replay_start]
[replay]
[/replay]

"""


@pytest.fixture
def units_db() -> UnitDatabase:
    db = UnitDatabase()
    db.add_units_tag(parse(UNITS_WML).root.first("units"))
    return db


@pytest.fixture
def gamedata(units_db) -> GameData:
    fake = GameInstall(
        "1.18.7", Path("/nonexistent/wesnoth"), Path("/nonexistent"), Path("/nonexistent")
    )
    return GameData(fake, units=units_db)


def _with_more_sides(text: str) -> str:
    """SAVE_WML with side 1 on team "good", plus an enemy and an allied AI side."""
    side1 = "\t\tincome=0\n\t\tside=1\n"
    text = text.replace(side1, side1 + '\t\tteam_name="good"\n')
    extra = ""
    for number, team, color, uid, x in ((2, "bad", "blue", 3, 3), (3, "good", "green", 4, 1)):
        extra += (
            f'\t[side]\n\t\tcolor="{color}"\n\t\tcontroller="ai"\n\t\tgold=50\n'
            f'\t\tname="Side{number}"\n\t\tside={number}\n\t\tteam_name="{team}"\n'
            f'\t\t[unit]\n\t\t\thitpoints=20\n\t\t\tid="Foe-{number}"\n'
            f'\t\t\tname="Foe{number}"\n\t\t\tside={number}\n\t\t\ttype="Spearman"\n'
            f"\t\t\tunderlying_id={uid}\n\t\t\tx={x}\n\t\t\ty=3\n\t\t[/unit]\n\t[/side]\n"
        )
    return text.replace("[/snapshot]", extra + "[/snapshot]", 1)


@pytest.fixture
def three_sides(gamedata, tmp_path) -> Save:
    """The test save with side 2 (AI, enemy) and side 3 (AI, ally of side 1)."""
    s = Save(parse(_with_more_sides(SAVE_WML)), tmp_path / "TC-Three.gz")
    s.attach_gamedata(gamedata)
    return s


@pytest.fixture
def save(gamedata, tmp_path) -> Save:
    path = tmp_path / "TC-Field.gz"
    s = Save(parse(SAVE_WML), path)
    s.attach_gamedata(gamedata)
    return s
