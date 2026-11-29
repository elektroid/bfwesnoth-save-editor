# SPDX-License-Identifier: GPL-2.0-or-later
"""Effective unit stats: unit type + [modifications] + saved overrides.

Ports the parts of ``unit::advance_to`` / ``unit::add_modification`` /
``unit::apply_builtin_effect`` and ``attack_type::apply_modification``
(1.18 ``src/units/*.cpp``) that matter for displaying and editing.
Unit filters inside ``[effect]`` (``[filter]``) are not evaluated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..gamedata.units import Attack, UnitDatabase, UnitType, trait_display_name
from ..wml import Tag

_LEADING_INT = re.compile(r"^\s*([+-]?\d+)")

# Attributes unit::init reads back as overrides of the unit type.
OVERRIDE_ATTRS = ("max_hitpoints", "max_experience", "max_moves", "level")


def stoi(s: str) -> int:
    m = _LEADING_INT.match(s or "")
    return int(m.group(1)) if m else 0


def div100rounded(num: int) -> int:
    return -((-num + 50) // 100) if num < 0 else (num + 50) // 100


def apply_modifier(number: int, amount: str, minimum: int = 0) -> int:
    """``utils::apply_modifier``: ``"+3"``, ``"-20%"``, ..."""
    value = stoi(amount)
    if amount.endswith("%"):
        value = div100rounded(number * value)
    value += number
    if minimum > 0 and value < minimum:
        value = minimum
    return value


def _cpp_div(a: int, b: int) -> int:
    """C++ integer division (truncates toward zero)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


def experience_needed(experience: int, modifier: int = 100) -> int:
    return max(1, (experience * modifier + 50) // 100)


@dataclass
class UnitStats:
    type: UnitType | None
    level: int
    max_hp: int
    max_xp: int
    max_moves: int
    attacks: list[Attack] = field(default_factory=list)
    abilities: list[str] = field(default_factory=list)
    traits: list[tuple[str, str]] = field(default_factory=list)  # (id, display name)
    loyal: bool = False
    overrides: dict[str, int] = field(
        default_factory=dict
    )  # saved values that won over the computation


def _matches(attack: Attack, effect: Tag) -> bool:
    for key, value in (("range", attack.range), ("name", attack.name), ("type", attack.type)):
        want = effect.get(key)
        if want and value not in [w.strip() for w in want.split(",")]:
            return False
    want = effect.get("special")
    return not (want and not set(w.strip() for w in want.split(",")) & set(attack.specials))


def _apply_attack(attack: Attack, effect: Tag) -> None:
    g = effect.get
    if v := g("set_damage"):
        attack.damage = max(0, stoi(v))
    if v := g("increase_damage"):
        attack.damage = max(0, apply_modifier(attack.damage, v))
    if v := g("set_attacks"):
        attack.number = max(0, stoi(v))
    if v := g("increase_attacks"):
        attack.number = apply_modifier(attack.number, v, 1)


class _Calc:
    def __init__(self, ut: UnitType | None, exp_modifier: int) -> None:
        self.level = ut.level if ut else 0
        self.max_hp = ut.hitpoints if ut else 1
        self.max_xp = experience_needed(ut.experience, exp_modifier) if ut else 1
        self.max_moves = ut.movement if ut else 0
        self.attacks = [a.copy() for a in ut.attacks] if ut else []
        self.abilities = list(ut.abilities) if ut else []
        self.loyal = False

    def effect(self, e: Tag) -> None:
        apply_to = e.get("apply_to", "") or ""
        g = e.get
        if apply_to == "hitpoints":
            if v := g("set_total"):
                self.max_hp = _cpp_div(stoi(v) * self.max_hp, 100) if v.endswith("%") else stoi(v)
            if v := g("increase_total"):
                self.max_hp = apply_modifier(self.max_hp, v)
            self.max_hp = max(self.max_hp, 1)
        elif apply_to == "max_experience":
            if v := g("set"):
                self.max_xp = _cpp_div(stoi(v) * self.max_xp, 100) if v.endswith("%") else stoi(v)
            if v := g("increase"):
                self.max_xp = apply_modifier(self.max_xp, v, 1)
        elif apply_to == "movement":
            if v := g("increase"):
                self.max_moves = apply_modifier(self.max_moves, v, 1)
            if v := g("set"):
                self.max_moves = stoi(v)
        elif apply_to == "attack":
            for a in self.attacks:
                if _matches(a, e):
                    _apply_attack(a, e)
        elif apply_to == "new_attack":
            self.attacks.append(Attack.from_tag(e))
        elif apply_to == "remove_attacks":
            self.attacks = [a for a in self.attacks if not _matches(a, e)]
        elif apply_to == "new_ability":
            ab = e.first("abilities")
            for a in ab.tags() if ab is not None else []:
                label = a.get("name") or ""
                if label and label not in self.abilities:
                    self.abilities.append(label)
        elif apply_to == "level":
            if v := g("set"):
                self.level = stoi(v)
            if v := g("increase"):
                self.level = apply_modifier(self.level, v)
        elif apply_to == "loyal":
            self.loyal = True

    def modification(self, mod: Tag) -> None:
        for e in mod.tags("effect"):
            times_s = e.get("times", "") or ""
            if times_s == "per level" and e.get("apply_to") != "level":
                times = self.level
            else:
                times = stoi(times_s) if times_s else 1
            for _ in range(max(times, 0)):
                self.effect(e)


def resolve_type(unit: Tag, db: UnitDatabase | None) -> UnitType | None:
    if db is None:
        return None
    type_id = unit.get("parent_type") or unit.get("type") or ""
    ut = db.get(type_id)
    if ut is None:
        return None
    return ut.for_unit(unit.get("gender", "male") or "male", unit.get("variation", "") or "")


def compute_stats(
    unit: Tag,
    db: UnitDatabase | None,
    exp_modifier: int = 100,
    *,
    use_overrides: bool = True,
) -> UnitStats:
    """Stats as the game computes them when it loads ``unit``."""
    ut = resolve_type(unit, db)
    calc = _Calc(ut, exp_modifier)
    mods = unit.first("modifications")
    traits: list[tuple[str, str]] = []
    if mods is not None:
        for m in mods.tags():
            calc.modification(m)
            if m.name == "trait":
                tid = m.get("id", "") or ""
                traits.append((tid, trait_display_name(m, unit.get("gender") or "male")))

    stats = UnitStats(
        type=ut,
        level=calc.level,
        max_hp=calc.max_hp,
        max_xp=calc.max_xp,
        max_moves=calc.max_moves,
        attacks=calc.attacks,
        abilities=calc.abilities,
        traits=traits,
        loyal=calc.loyal or unit.get("upkeep") == "loyal",
    )
    if not use_overrides:
        return stats
    # unit::init: saved values override the type-derived ones.
    for attr, field_name, floor in (
        ("level", "level", None),
        ("max_hitpoints", "max_hp", 1),
        ("max_moves", "max_moves", 0),
        ("max_experience", "max_xp", 1),
    ):
        v = unit.get_int(attr)
        if v is not None:
            if floor is not None:
                v = max(floor, v)
            stats.overrides[attr] = v
            setattr(stats, field_name, v)
    saved_attacks = unit.tags("attack")
    if saved_attacks:
        stats.attacks = [Attack.from_tag(a) for a in saved_attacks]
    if ut is None:
        stats.max_hp = unit.get_int("max_hitpoints") or unit.get_int("hitpoints", 1) or 1
        stats.max_xp = unit.get_int("max_experience") or 1
        stats.max_moves = unit.get_int("max_moves") or unit.get_int("moves", 0) or 0
    return stats
