# SPDX-License-Identifier: GPL-2.0-or-later
"""Save / Side / Unit: a domain view over a savegame's WML tree.

Edits go straight into the tree, so writing the document saves them. Only
``[snapshot]`` (mid-scenario) or ``[carryover_sides_start]`` (start of
scenario) are ever modified; replays are read-only.
"""

from __future__ import annotations

import copy
import enum
import random
from dataclasses import dataclass
from pathlib import Path

from ..gamedata import GameData, UnitDatabase, UnitType
from ..gamedata.colors import RGB, STANDARD_REPS
from ..gamedata.terrain import parse_map_data, split_code
from ..wml import Compression, Document, Tag, read_document
from .hexgrid import distance
from .stats import UnitStats, compute_stats


class SaveKind(enum.Enum):
    START = "start"
    MID = "mid"
    REPLAY = "replay"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return {
            SaveKind.START: "Start of scenario",
            SaveKind.MID: "Mid-scenario",
            SaveKind.REPLAY: "Replay",
            SaveKind.UNKNOWN: "Unknown",
        }[self]


def detect_kind(root: Tag) -> SaveKind:
    """Same test as ``extract_summary_from_config`` (``src/save_index.cpp``)."""
    snapshot = root.first("snapshot")
    if snapshot is not None and snapshot.first("side") is not None:
        return SaveKind.MID
    replay = root.first("replay")
    if replay is not None and replay.items:
        return SaveKind.REPLAY
    if root.first("carryover_sides_start") is not None:
        return SaveKind.START
    return SaveKind.UNKNOWN


class ReadOnlyError(RuntimeError):
    pass


# [status] flags a player may want to toggle, with labels.
EDITABLE_STATUSES = {
    "poisoned": "Poisoned",
    "slowed": "Slowed",
    "petrified": "Petrified",
    "unhealable": "Unhealable",
    "invulnerable": "Invulnerable",
    "guardian": "Guardian",
}

# Attributes / children that unit::init reads back as overrides of the unit
# type. They must go when the type changes, or the old type's values stick.
_TYPE_DERIVED_ATTRS = (
    "race",
    "level",
    "undead_variation",
    "max_attacks",
    "zoc",
    "description",
    "cost",
    "ellipse",
    "halo",
    "usage",
    "profile",
    "small_profile",
    "max_hitpoints",
    "max_moves",
    "max_experience",
    "vision",
    "jamming",
    "advances_to",
    "alignment",
    "flying",
    "parent_type",
    "image_icon",
)
_TYPE_DERIVED_TAGS = (
    "attack",
    "special_note",
    "advancement",
    "abilities",
    "movement_costs",
    "vision_costs",
    "jamming_costs",
    "defense",
    "resistance",
)


def _bool_attr(tag: Tag, key: str) -> bool:
    return bool(tag.get_bool(key, False))


class Unit:
    def __init__(self, tag: Tag, side: Side) -> None:
        self.tag = tag
        self.side = side
        self._stats: UnitStats | None = None

    def __repr__(self) -> str:
        return f"<Unit {self.id} {self.type_id}>"

    @property
    def save(self) -> Save:
        return self.side.save

    def _changed(self) -> None:
        self._stats = None
        self.save.mark_dirty()

    def _check(self) -> None:
        self.save.check_editable()

    # ---- identity ----------------------------------------------------------

    @property
    def id(self) -> str:
        return self.tag.get("id", "") or ""

    @property
    def underlying_id(self) -> int:
        return self.tag.get_int("underlying_id", 0) or 0

    @property
    def name(self) -> str:
        return self.tag.get("name", "") or ""

    @name.setter
    def name(self, value: str) -> None:
        self._check()
        self.tag.set("name", value)
        self._changed()

    @property
    def type_id(self) -> str:
        return self.tag.get("type", "") or ""

    @property
    def gender(self) -> str:
        return self.tag.get("gender", "male") or "male"

    @property
    def is_leader(self) -> bool:
        return _bool_attr(self.tag, "canrecruit")

    @property
    def unrenamable(self) -> bool:
        return _bool_attr(self.tag, "unrenamable")

    @property
    def location(self) -> tuple[int, int] | None:
        x, y = self.tag.get_int("x"), self.tag.get_int("y")
        if x is None or y is None or x < 1 or y < 1:
            return None
        return x, y

    @property
    def on_map(self) -> bool:
        return self.location is not None

    @property
    def type(self) -> UnitType | None:
        return self.stats.type

    @property
    def type_name(self) -> str:
        ut = self.type
        if ut is not None:
            return ut.name
        return self.tag.get("language_name") or self.type_id

    @property
    def display_name(self) -> str:
        return self.name or self.type_name

    # ---- stats -------------------------------------------------------------

    @property
    def stats(self) -> UnitStats:
        if self._stats is None:
            self._stats = compute_stats(self.tag, self.save.units_db, self.save.experience_modifier)
        return self._stats

    @property
    def hp(self) -> int:
        return self.tag.get_int("hitpoints", self.stats.max_hp) or 0

    @hp.setter
    def hp(self, value: int) -> None:
        self._check()
        self.tag.set("hitpoints", max(1, int(value)))
        self._changed()

    @property
    def xp(self) -> int:
        return self.tag.get_int("experience", 0) or 0

    @xp.setter
    def xp(self, value: int) -> None:
        self._check()
        self.tag.set("experience", max(0, int(value)))
        self._changed()

    @property
    def moves(self) -> int:
        return self.tag.get_int("moves", self.stats.max_moves) or 0

    @moves.setter
    def moves(self, value: int) -> None:
        self._check()
        self.tag.set("moves", max(0, int(value)))
        self._changed()

    def set_max_override(self, attr: str, value: int | None) -> None:
        """Set or clear ``max_hitpoints`` / ``max_experience`` / ``max_moves``.

        The game keeps such an override until the unit's next level-up.
        """
        if attr not in ("max_hitpoints", "max_experience", "max_moves"):
            raise ValueError(attr)
        self._check()
        self.tag.set(
            attr, None if value is None else max(0 if attr == "max_moves" else 1, int(value))
        )
        self._changed()
        if attr == "max_hitpoints" and self.hp > self.stats.max_hp:
            self.hp = self.stats.max_hp

    # ---- statuses ----------------------------------------------------------

    def statuses(self) -> dict[str, bool]:
        st = self.tag.first("status")
        flags = {}
        if st is not None:
            for a in st.attrs():
                flags[a.name] = a.value in ("yes", "true")
        if _bool_attr(self.tag, "invulnerable"):
            flags["invulnerable"] = True
        if self.tag.get("ai_special") == "guardian":
            flags["guardian"] = True
        return flags

    def set_status(self, name: str, on: bool) -> None:
        self._check()
        st = self.tag.first("status")
        if st is None:
            st = Tag("status")
            self.tag.append(st)
        st.set(name, True if on else None)
        if name == "invulnerable" and not on:
            self.tag.set("invulnerable", None)
        self._changed()

    # ---- traits ------------------------------------------------------------

    def _mods(self, create: bool = False) -> Tag | None:
        m = self.tag.first("modifications")
        if m is None and create:
            m = Tag("modifications")
            self.tag.append(m)
        return m

    def trait_tags(self) -> list[Tag]:
        m = self._mods()
        return m.tags("trait") if m is not None else []

    def trait_ids(self) -> list[str]:
        return [t.get("id", "") or "" for t in self.trait_tags()]

    def _drop_redundant_overrides(self) -> None:
        """Remove saved max_* / [attack] values that just repeat the computed ones.

        The engine writes them whenever they ever changed; left in place they
        would mask the effect of the trait or type change we're about to make.
        Genuine overrides (differing from the computation) are kept.
        """
        db = self.save.units_db
        if db is None:
            return
        base = compute_stats(self.tag, db, self.save.experience_modifier, use_overrides=False)
        if base.type is None:
            return
        for attr, val in (
            ("max_hitpoints", base.max_hp),
            ("max_experience", base.max_xp),
            ("max_moves", base.max_moves),
            ("level", base.level),
        ):
            if self.tag.get_int(attr) == val:
                self.tag.set(attr, None)
        saved = self.tag.tags("attack")
        if saved and [(a.get("name"), a.get_int("damage"), a.get_int("number")) for a in saved] == [
            (a.name, a.damage, a.number) for a in base.attacks
        ]:
            for a in saved:
                self.tag.remove(a)

    def _rescale_hp_after(self, old_max: int, was_full: bool) -> None:
        self._stats = None
        new_max = self.stats.max_hp
        hp = self.tag.get_int("hitpoints", old_max) or 1
        self.tag.set("hitpoints", new_max if was_full else max(1, min(hp, new_max)))
        if self.tag.get_int("moves") is not None:
            self.tag.set("moves", min(self.tag.get_int("moves") or 0, self.stats.max_moves))

    def add_trait(self, trait: Tag) -> None:
        self._check()
        if trait.get("id") in self.trait_ids():
            return
        old_max, was_full = self.stats.max_hp, self.hp >= self.stats.max_hp
        self._drop_redundant_overrides()
        mods = self._mods(create=True)
        assert mods is not None
        new = trait.deepcopy()
        new.name = "trait"
        last_trait = max(
            (i for i, it in enumerate(mods.items) if isinstance(it, Tag) and it.name == "trait"),
            default=-1,
        )
        mods.items.insert(last_trait + 1, new)
        self._rescale_hp_after(old_max, was_full)
        self._changed()

    def remove_trait(self, trait_id: str) -> None:
        self._check()
        mods = self._mods()
        if mods is None:
            return
        targets = [t for t in mods.tags("trait") if t.get("id") == trait_id]
        if not targets:
            return
        old_max, was_full = self.stats.max_hp, self.hp >= self.stats.max_hp
        self._drop_redundant_overrides()
        for t in targets:
            mods.remove(t)
        if trait_id == "loyal" and self.tag.get("upkeep") == "loyal":
            self.tag.set("upkeep", "full")
        self._rescale_hp_after(old_max, was_full)
        self._changed()

    def available_traits(self) -> list[Tag]:
        """Traits this unit could have, plus any defined elsewhere (e.g. loyal)."""
        db = self.save.units_db
        if db is None:
            return []
        ut = self.type
        traits = db.available_traits(ut) if ut is not None else []
        ids = {t.get("id") for t in traits}
        extras = [t for tid, t in sorted(db.known_traits.items()) if tid not in ids]
        return traits + extras

    # ---- type changes ------------------------------------------------------

    def can_level_up(self) -> bool:
        ut = self.type
        return ut is not None and (bool(ut.advances_to) or bool(ut.amlas))

    def change_type(self, new_type_id: str, *, heal: bool = True, keep_xp: bool = False) -> None:
        """Turn the unit into another unit type, as the game would on advancement."""
        self._check()
        db = self.save.units_db
        new_base = db.get(new_type_id) if db is not None else None
        if new_base is None:
            raise ValueError(f"unknown unit type {new_type_id!r}")
        self._drop_redundant_overrides()
        for a in _TYPE_DERIVED_ATTRS:
            self.tag.set(a, None)
        for name in _TYPE_DERIVED_TAGS:
            for t in self.tag.tags(name):
                self.tag.remove(t)
        if self.gender not in new_base.genders:
            self.tag.set("gender", new_base.genders[0])
        variation = self.tag.get("variation", "") or ""
        if variation and variation not in new_base.variation_ids:
            self.tag.set("variation", "")
        self.tag.set("type", new_type_id)
        ut = new_base.for_unit(self.gender, self.tag.get("variation", "") or "")
        if ut.image:
            self.tag.set("image", ut.image)
        name_attr = ut.cfg.attr("name")
        if name_attr is not None and self.tag.attr("language_name") is not None:
            self.tag.attr("language_name").parts = copy.deepcopy(name_attr.parts)  # type: ignore[union-attr]
        self._stats = None
        st = self.stats
        if heal or self.hp > st.max_hp:
            self.tag.set("hitpoints", st.max_hp)
        if not keep_xp:
            self.tag.set("experience", 0)
        elif self.xp > st.max_xp:
            self.tag.set("experience", st.max_xp)
        self.tag.set("moves", st.max_moves)
        self.tag.set("attacks_left", 1)
        self._changed()

    def level_up(self, target_type_id: str | None = None) -> str:
        """Advance like the game does: new type (or an AMLA), full heal, XP overflow kept.

        Returns a short description of what happened.
        """
        self._check()
        ut = self.type
        if ut is None:
            raise ValueError("unit type unknown; cannot level up")
        overflow = max(0, self.xp - self.stats.max_xp)
        if ut.advances_to:
            target = target_type_id or ut.advances_to[0]
            if target not in ut.advances_to:
                raise ValueError(f"{ut.id} cannot advance to {target}")
            self.change_type(target, heal=True)
            self.tag.set("experience", overflow)
            self._changed()
            return f"advanced to {self.type_name}"
        amla = self._next_amla(ut)
        if amla is None:
            raise ValueError(f"{ut.id} has no further advancement")
        self._drop_redundant_overrides()
        mods = self._mods(create=True)
        assert mods is not None
        mods.append(amla.deepcopy())
        self._stats = None
        self.tag.set("hitpoints", self.stats.max_hp)
        self.tag.set("experience", overflow)
        self._changed()
        return "gained an after-max-level advancement (AMLA)"

    def _next_amla(self, ut: UnitType) -> Tag | None:
        mods = self._mods()
        taken = mods.tags("advancement") if mods is not None else []
        for adv in ut.amlas:
            max_times = adv.get_int("max_times", 1)
            max_times = 1 if max_times is None else max_times  # -1 means unlimited
            done = sum(1 for m in taken if m.get("id") == adv.get("id"))
            if max_times < 0 or done < max_times:
                return adv
        return None

    # ---- location ----------------------------------------------------------

    def move_to_recall(self) -> None:
        self._check()
        if self.save.kind is not SaveKind.MID:
            return
        self.tag.set("x", None)
        self.tag.set("y", None)
        self.tag.set("goto_x", -999)
        self.tag.set("goto_y", -999)
        self._changed()

    def move_to(self, x: int, y: int) -> None:
        self._check()
        problem = self.save.placement_problem(x, y, ignore=self)
        if problem:
            raise ValueError(problem)
        # keep x/y in sorted attribute position, as the engine writes them
        self.tag.set("x", int(x))
        self.tag.set("y", int(y))
        self._changed()

    # ---- images ------------------------------------------------------------

    @property
    def image(self) -> str:
        return self.tag.get("image") or (self.type.image if self.type else "") or ""

    @property
    def profile(self) -> str:
        return self.tag.get("profile") or (self.type.profile if self.type else "") or ""


class Side:
    def __init__(self, tag: Tag, save: Save, index: int) -> None:
        self.tag = tag
        self.save = save
        self.index = index
        self.units = [Unit(u, self) for u in tag.tags("unit")]

    def __repr__(self) -> str:
        return f"<Side {self.number} {self.name!r}>"

    @property
    def number(self) -> int:
        return self.tag.get_int("side") or self.tag.get_int("side_number") or (self.index + 1)

    @property
    def name(self) -> str:
        t = self.tag
        return (
            t.get("current_player")
            or t.get("name")
            or t.get("save_id")
            or (self.leader.display_name if self.leader else "")
            or f"Side {self.number}"
        )

    @property
    def controller(self) -> str:
        return self.tag.get("controller", "human") or "human"

    @property
    def is_human(self) -> bool:
        return self.controller == "human"

    @property
    def team_name(self) -> str:
        return self.tag.get("user_team_name") or self.tag.get("team_name") or ""

    @property
    def color(self) -> str:
        gd = self.save.gamedata
        color = self.tag.get("color")
        if gd is not None:
            return gd.colors.side_color_id(self.number, color)
        return color or "red"

    @property
    def rgb(self) -> RGB:
        """The side's representative team color (as on the game's mini-map)."""
        gd = self.save.gamedata
        rgb = gd.colors.rep(self.color) if gd is not None else None
        # a color id the game doesn't know (e.g. from an add-on) gets a plain red
        return rgb or STANDARD_REPS.get(self.color, (200, 40, 40))

    @property
    def teams(self) -> set[str]:
        """Team ids from ``team_name=`` (comma-separated; empty means the side number).

        Sides sharing a team id are allies, as in ``team::calculate_is_enemy``.
        """
        raw = self.tag.get("team_name") or ""
        return {t.strip() for t in raw.split(",") if t.strip()} or {str(self.number)}

    def is_ally_of(self, other: Side) -> bool:
        return other is self or bool(self.teams & other.teams)

    @property
    def relation(self) -> str:
        """``player``, ``ally`` or ``enemy``, seen from the human side(s).

        Empty when no side is human-controlled.
        """
        if self.is_human:
            return "player"
        humans = [s for s in self.save.sides if s.is_human]
        if not humans:
            return ""
        return "ally" if any(self.is_ally_of(h) for h in humans) else "enemy"

    @property
    def gold(self) -> int:
        return self.tag.get_int("gold", 0) or 0

    @gold.setter
    def gold(self, value: int) -> None:
        self.save.check_editable()
        self.tag.set("gold", int(value))
        self.save.mark_dirty()

    @property
    def has_income(self) -> bool:
        return self.tag.attr("income") is not None

    @property
    def income(self) -> int:
        """The side's income bonus (``income=``), on top of base and village income."""
        return self.tag.get_int("income", 0) or 0

    @income.setter
    def income(self, value: int) -> None:
        self.save.check_editable()
        self.tag.set("income", int(value))
        self.save.mark_dirty()

    @property
    def villages(self) -> int:
        return len(self.tag.tags("village"))

    @property
    def recruits(self) -> list[str]:
        return [r for r in (self.tag.get("recruit", "") or "").split(",") if r]

    @property
    def leader(self) -> Unit | None:
        return next((u for u in self.units if u.is_leader), None)

    def remove_unit(self, unit: Unit) -> None:
        self.save.check_editable()
        self.tag.remove(unit.tag)
        self.units.remove(unit)
        self.save.mark_dirty()

    def add_unit(
        self,
        type_id: str,
        *,
        name: str | None = None,
        gender: str | None = None,
        traits: list[Tag] | None = None,
        location: tuple[int, int] | None = None,
        rng: random.Random | None = None,
    ) -> Unit:
        """Create a new unit of ``type_id`` on this side (recall list unless ``location``).

        ``traits=None`` rolls random traits the way the game does (must-have
        traits first, then random ones up to the race's trait count).
        """
        self.save.check_editable()
        db = self.save.units_db
        base = db.get(type_id) if db is not None else None
        if db is None or base is None:
            raise ValueError(f"unknown unit type {type_id!r}")
        rng = rng or random.Random()
        gender = gender if gender in base.genders else rng.choice(base.genders)
        ut = base.for_unit(gender)
        race = db.race_of(ut)
        if name is None:
            name = race.random_name(gender, rng) if race else ""
        if traits is None:
            pool = db.available_traits(ut)
            chosen = [t for t in pool if t.get("availability") == "musthave"]
            candidates = [t for t in pool if t.get("availability") != "musthave"]
            while len(chosen) < db.num_traits(ut) and candidates:
                chosen.append(candidates.pop(rng.randrange(len(candidates))))
            traits = chosen
        if location is not None:
            problem = self.save.placement_problem(*location)
            if problem:
                raise ValueError(problem)

        uid = self.save.take_underlying_id()
        tag = Tag("unit")
        for key, value in (
            ("attacks_left", 1),
            ("canrecruit", False),
            ("experience", 0),
            ("facing", "s"),
            ("gender", gender),
            ("generate_name", False),
            ("goto_x", -999),
            ("goto_y", -999),
            ("id", f"{type_id}-{uid}"),
            ("image", ut.image),
            ("name", name),
            ("random_traits", False),
            ("side", self.number),
            ("type", type_id),
            ("underlying_id", uid),
            ("upkeep", "full"),
        ):
            tag.set(key, value)
        name_attr = ut.cfg.attr("name")
        if name_attr is not None:
            tag.set("language_name", "")
            tag.attr("language_name").parts = copy.deepcopy(name_attr.parts)  # type: ignore[union-attr]
        if location is not None:
            tag.set("x", location[0])
            tag.set("y", location[1])
        mods = Tag("modifications")
        for t in traits:
            nt = t.deepcopy()
            nt.name = "trait"
            mods.append(nt)
        tag.append(mods)
        tag.append(Tag("variables"))
        tag.append(Tag("status"))
        # insert after the side's last unit to keep units together
        last = max(
            (i for i, it in enumerate(self.tag.items) if isinstance(it, Tag) and it.name == "unit"),
            default=None,
        )
        if last is None:
            self.tag.append(tag)
        else:
            self.tag.items.insert(last + 1, tag)
        unit = Unit(tag, self)
        st = unit.stats
        tag.set("hitpoints", st.max_hp)
        tag.set("moves", st.max_moves)
        if any(t.get("id") == "loyal" for t in traits):
            tag.set("upkeep", "loyal")
        self.units.append(unit)
        self.save.mark_dirty()
        return unit


@dataclass
class MapInfo:
    rows: list[list[str]]  # terrain codes, including the 1-hex border

    @property
    def width(self) -> int:  # playable width
        return max((len(r) for r in self.rows), default=2) - 2

    @property
    def height(self) -> int:
        return len(self.rows) - 2

    def terrain(self, x: int, y: int) -> str | None:
        """Terrain at 1-based playable coordinates (map_data includes the border)."""
        if 0 <= y < len(self.rows) and 0 <= x < len(self.rows[y]):
            return self.rows[y][x]
        return None

    def in_bounds(self, x: int, y: int) -> bool:
        return 1 <= x <= self.width and 1 <= y <= self.height


class Save:
    def __init__(
        self, doc: Document, path: Path | None = None, compression: Compression = Compression.GZIP
    ) -> None:
        self.doc = doc
        self.path = path
        self.compression = compression
        self.root = doc.root
        self.kind = detect_kind(self.root)
        self.gamedata: GameData | None = None
        self.dirty = False
        if self.kind is SaveKind.MID:
            self.state = self.root.first("snapshot")
        elif self.kind is SaveKind.START:
            self.state = self.root.first("carryover_sides_start")
        else:
            self.state = self.root.first("replay_start") or self.root.first("scenario")
        state = self.state or Tag("")
        self.sides = [Side(t, self, i) for i, t in enumerate(state.tags("side"))]

    @classmethod
    def load(cls, path: str | Path) -> Save:
        doc, compression = read_document(path)
        return cls(doc, Path(path), compression)

    # ---- state -------------------------------------------------------------

    @property
    def editable(self) -> bool:
        return self.kind in (SaveKind.START, SaveKind.MID) and self.state is not None

    def check_editable(self) -> None:
        if not self.editable:
            raise ReadOnlyError(f"{self.kind.label} saves can't be edited")

    def mark_dirty(self) -> None:
        self.dirty = True

    def attach_gamedata(self, gd: GameData | None) -> None:
        self.gamedata = gd
        for s in self.sides:
            for u in s.units:
                u._stats = None

    @property
    def units_db(self) -> UnitDatabase | None:
        return self.gamedata.units if self.gamedata else None

    # ---- metadata ----------------------------------------------------------

    def _top(self, key: str) -> str:
        return self.root.get(key, "") or ""

    @property
    def version(self) -> str:
        return self._top("version")

    @property
    def label(self) -> str:
        return self._top("label") or (self.path.stem if self.path else "")

    @property
    def campaign_id(self) -> str:
        return self._top("campaign")

    @property
    def campaign_name(self) -> str:
        return self._top("campaign_name") or self.campaign_id

    @property
    def campaign_define(self) -> str:
        return self._top("campaign_define")

    @property
    def campaign_type(self) -> str:
        return self._top("campaign_type")

    @property
    def difficulty(self) -> str:
        return self._top("difficulty")

    @property
    def experience_modifier(self) -> int:
        mp = self.root.first("multiplayer")
        return (mp.get_int("experience_modifier", 100) if mp is not None else 100) or 100

    @property
    def scenario_id(self) -> str:
        if self.kind is SaveKind.START and self.state is not None:
            return self.state.get("next_scenario", "") or ""
        return (self.state.get("id", "") if self.state is not None else "") or ""

    @property
    def scenario_name(self) -> str:
        if self.kind is SaveKind.START:
            # "EI-Northern Outpost" -> "Northern Outpost"
            label, abbrev = self.label, self._top("abbrev")
            if abbrev and label.startswith(abbrev + "-"):
                return label[len(abbrev) + 1 :]
            return label
        return (self.state.get("name", "") if self.state is not None else "") or self.scenario_id

    # ---- turns -------------------------------------------------------------

    @property
    def has_turns(self) -> bool:
        return self.kind in (SaveKind.MID, SaveKind.REPLAY) and self.state is not None

    @property
    def turn(self) -> int | None:
        return self.state.get_int("turn_at", 1) if self.has_turns else None  # type: ignore[union-attr]

    @turn.setter
    def turn(self, value: int) -> None:
        self.check_editable()
        if self.kind is not SaveKind.MID:
            raise ReadOnlyError("the turn only exists in mid-scenario saves")
        assert self.state is not None
        self.state.set("turn_at", max(1, int(value)))
        variables = self.state.first("variables")
        if variables is not None and variables.attr("turn_number") is not None:
            variables.set("turn_number", max(1, int(value)))
        self.mark_dirty()

    @property
    def turn_limit(self) -> int | None:
        """``None`` when there is no limit."""
        if not self.has_turns:
            return None
        v = self.state.get_int("turns", -1)  # type: ignore[union-attr]
        return None if v is None or v < 0 else v

    @turn_limit.setter
    def turn_limit(self, value: int | None) -> None:
        self.check_editable()
        if self.kind is not SaveKind.MID:
            raise ReadOnlyError("the turn limit only exists in mid-scenario saves")
        assert self.state is not None
        self.state.set("turns", -1 if value is None else max(1, int(value)))
        self.mark_dirty()

    # ---- units & map -------------------------------------------------------

    def all_units(self) -> list[Unit]:
        return [u for s in self.sides for u in s.units]

    def unit_at(self, x: int, y: int) -> Unit | None:
        return next((u for u in self.all_units() if u.location == (x, y)), None)

    def map(self) -> MapInfo | None:
        data = self.state.get("map_data") if self.state is not None else None
        if not data:
            return None
        cached = getattr(self, "_map_cache", None)
        if cached is None or cached[0] is not data:
            cached = self._map_cache = (data, MapInfo(parse_map_data(data)))
        return cached[1]

    def placement_problem(self, x: int, y: int, ignore: Unit | None = None) -> str | None:
        """Why a unit can't be put at (x, y), or None when it can."""
        if self.kind is not SaveKind.MID:
            return "units can only be placed on the map in mid-scenario saves"
        m = self.map()
        if m is None:
            return "this save has no map"
        if not m.in_bounds(x, y):
            return f"({x}, {y}) is outside the map"
        occupant = self.unit_at(x, y)
        if occupant is not None and occupant is not ignore:
            return f"({x}, {y}) is occupied by {occupant.display_name}"
        code = m.terrain(x, y) or ""
        _, base, overlay = split_code(code)
        if base.startswith("X") or overlay.startswith("^X"):
            return f"({x}, {y}) is impassable terrain"
        return None

    def free_hex_near(self, x: int, y: int) -> tuple[int, int] | None:
        """Nearest free, passable hex by hex distance (ties: top-most, then left-most)."""
        m = self.map()
        if m is None:
            return None
        hexes = [(cx, cy) for cy in range(1, m.height + 1) for cx in range(1, m.width + 1)]
        hexes.sort(key=lambda h: (distance((x, y), h), h[1], h[0]))
        return next((h for h in hexes if self.placement_problem(*h) is None), None)

    def take_underlying_id(self) -> int:
        """Next free ``underlying_id``, advancing the save's counter."""
        holder = self.state if self.state is not None else self.root
        used = max((u.underlying_id for u in self.all_units()), default=0)
        nxt = max(holder.get_int("next_underlying_unit_id", 0) or 0, used + 1)
        holder.set("next_underlying_unit_id", nxt + 1)
        return nxt
