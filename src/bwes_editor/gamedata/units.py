# SPDX-License-Identifier: GPL-2.0-or-later
"""Unit types, races and traits from preprocessed game data.

Inheritance follows the 1.18 engine (``src/units/types.cpp``):
``[base_unit]`` and gendered ``[male]``/``[female]`` blocks inherit by
default, ``[variation]`` only with ``inherit=yes``. Merging uses
``config::merge_with`` semantics (``src/config.cpp``).
"""

from __future__ import annotations

import copy
from collections import defaultdict
from dataclasses import dataclass, field

from ..wml import Attribute, Tag


def ui_text(text: str | None) -> str:
    """A translatable string as shown in English: drop a ``context^`` prefix.

    The engine does the same with ``sgettext`` (everything up to the last ``^``),
    e.g. ``female^Mage`` -> ``Mage``.
    """
    if not text:
        return ""
    return text.rsplit("^", 1)[-1]


def trait_display_name(trait: Tag, gender: str = "male") -> str:
    name = trait.get("female_name") if gender == "female" else None
    return ui_text(name or trait.get("name") or trait.get("id"))


# ---- config merging (engine semantics) ----------------------------------


def _set_parts(dst: Tag, a: Attribute) -> None:
    done = False
    for item in dst.items:
        if isinstance(item, Attribute) and item.name == a.name:
            item.parts = copy.deepcopy(a.parts)
            done = True
    if not done:
        dst.items.insert(_first_tag_index(dst), Attribute(a.name, copy.deepcopy(a.parts)))


def _first_tag_index(tag: Tag) -> int:
    for n, i in enumerate(tag.items):
        if isinstance(i, Tag):
            return n
    return len(tag.items)


def merge_with(dst: Tag, src: Tag) -> None:
    """``config::merge_with``: ``src`` attributes win; same-named children merge pairwise."""
    for a in src.attrs():
        _set_parts(dst, a)
    by_name: dict[str, list[Tag]] = defaultdict(list)
    for c in src.tags():
        by_name[c.name].append(c)
    visits: dict[str, int] = defaultdict(int)
    to_remove: list[Tag] = []
    for child in dst.tags():
        lst = by_name.get(child.name)
        if lst is None or visits[child.name] >= len(lst):
            continue
        other = lst[visits[child.name]]
        visits[child.name] += 1
        if other.get_bool("__remove", False):
            to_remove.append(child)
        else:
            merge_with(child, other)
    for name in sorted(by_name):  # the engine walks a std::map, i.e. sorted tag names
        lst = by_name[name]
        while visits[name] < len(lst):
            dst.append(lst[visits[name]].deepcopy())
            visits[name] += 1
    for child in to_remove:
        dst.remove(child)


def inherit_from(cfg: Tag, base: Tag) -> Tag:
    """``config::inherit_from``: a copy of ``base`` with ``cfg`` merged over it."""
    scratch = base.deepcopy()
    merge_with(scratch, cfg)
    scratch.name = cfg.name
    return scratch


# ---- data classes --------------------------------------------------------


def _split(value: str | None) -> list[str]:
    return [s.strip() for s in (value or "").split(",") if s.strip() and s.strip() != "null"]


@dataclass(slots=True)
class Attack:
    name: str
    description: str
    type: str
    range: str
    damage: int
    number: int
    icon: str = ""
    specials: list[str] = field(default_factory=list)

    @classmethod
    def from_tag(cls, t: Tag) -> Attack:
        specials = []
        sp = t.first("specials")
        if sp is not None:
            for s in sp.tags():
                label = ui_text(s.get("name") or s.get("id") or s.name)
                if label:
                    specials.append(label)
        return cls(
            name=t.get("name", "") or "",
            description=ui_text(t.get("description") or t.get("name", "")),
            type=t.get("type", "") or "",
            range=t.get("range", "melee") or "melee",
            damage=t.get_int("damage", 0) or 0,
            number=t.get_int("number", 1) or 0,
            icon=t.get("icon", "") or "",
            specials=specials,
        )

    def copy(self) -> Attack:
        return copy.deepcopy(self)


class NameGrammar:
    """Port of ``context_free_grammar_generator`` (``name_generator=`` in a [race]).

    Lines are ``symbol=alternative|alternative``; ``{symbol}`` expands another
    symbol and generation starts at ``main``.
    """

    def __init__(self, source: str) -> None:
        self.rules: dict[str, list[list[str]]] = {}
        current: list[list[str]] | None = None
        filled: list[str] | None = None
        buf = ""
        i = 0
        while i < len(source):
            ch = source[i]
            if ch == "=":
                current = self.rules.setdefault(buf.strip(), [])
                filled = []
                current.append(filled)
                buf = ""
            elif ch == "\n":
                if filled is not None:
                    filled.append(buf)
                current = filled = None
                buf = ""
            elif ch == "|" and current is not None and filled is not None:
                filled.append(buf)
                filled = []
                current.append(filled)
                buf = ""
            elif ch == "\\" and source[i + 1 : i + 2] in ("n", "t"):
                i += 1
                buf += "\n" if source[i] == "n" else "\t"
            elif ch == "{" and filled is not None:
                filled.append(buf)
                buf = ""
            elif ch == "}" and filled is not None:
                filled.append("{" + buf.strip())
                buf = ""
            else:
                buf += ch
            i += 1
        if filled is not None:
            filled.append(buf)

    def generate(self, rng, symbol: str = "main", depth: int = 0) -> str:
        if symbol in ("!", "(", ")"):
            return {"!": "|", "(": "{", ")": "}"}[symbol]
        options = self.rules.get(symbol)
        if not options or depth > 30:
            return ""
        out = []
        for part in rng.choice(options):
            out.append(self.generate(rng, part[1:], depth + 1) if part.startswith("{") else part)
        return "".join(out)


@dataclass(slots=True)
class Race:
    id: str
    name: str
    num_traits: int
    ignore_global_traits: bool
    traits: list[Tag]
    male_names: list[str]
    female_names: list[str]
    grammars: dict[str, NameGrammar] = field(default_factory=dict)  # "" / "male" / "female"

    @classmethod
    def from_tag(cls, t: Tag) -> Race:
        lists: dict[str, list[str]] = {}
        grammars: dict[str, NameGrammar] = {}
        # name_generator_factory: per gender, a grammar beats a name list,
        # and the gender-less keys are the fallback.
        for g in ("", "male", "female"):
            prefix = f"{g}_" if g else ""
            src = t.get(f"{prefix}name_generator")
            if src:
                grammars[g] = NameGrammar(src)
            else:
                lists[g] = _split(t.get(f"{prefix}names"))
        for g in ("male", "female"):
            if g not in grammars and not lists.get(g) and "" in grammars:
                grammars[g] = grammars[""]
        return cls(
            id=t.get("id", "") or "",
            name=ui_text(
                t.get("name") or t.get("male_name") or t.get("plural_name") or t.get("id")
            ),
            num_traits=t.get_int("num_traits", 0) or 0,
            ignore_global_traits=bool(t.get_bool("ignore_global_traits", False)),
            traits=t.tags("trait"),
            male_names=lists.get("male") or lists.get("", []),
            female_names=lists.get("female") or lists.get("", []),
            grammars=grammars,
        )

    def random_name(self, gender: str, rng) -> str:
        """A name as the game would generate one for a new unit of this race.

        Grammar-based races use the grammar; list-based ones pick a name from
        the list (the game builds a Markov chain from it instead).
        """
        g = "female" if gender == "female" else "male"
        grammar = self.grammars.get(g)
        if grammar is not None:
            return grammar.generate(rng).strip()
        names = self.female_names if g == "female" else self.male_names
        return rng.choice(names) if names else ""


class UnitType:
    """A built unit type. Gender and variation sub-types are created on demand."""

    def __init__(self, cfg: Tag) -> None:
        self.cfg = cfg
        g = cfg.get
        self.id = g("id", "") or ""
        self.name = ui_text(g("name")) or self.id
        self.race = g("race", "") or ""
        self.level = cfg.get_int("level", 0) or 0
        self.hitpoints = cfg.get_int("hitpoints", 1) or 1
        self.movement = cfg.get_int("movement", 1) or 0
        self.experience = cfg.get_int("experience", 500) or 500
        self.cost = cfg.get_int("cost", 1) or 1
        self.alignment = g("alignment", "neutral") or "neutral"
        self.advances_to = _split(g("advances_to"))
        self.image = g("image", "") or ""
        self.profile = g("profile", "") or ""
        self.usage = g("usage", "") or ""
        self.genders = _split(g("gender")) or ["male"]
        self.num_traits = cfg.get_int("num_traits")  # None: use the race's
        self.ignore_race_traits = bool(cfg.get_bool("ignore_race_traits", False))
        self.traits = cfg.tags("trait")
        self.amlas = cfg.tags("advancement")
        self.attacks = [Attack.from_tag(a) for a in cfg.tags("attack")]
        self.abilities: list[str] = []
        ab = cfg.first("abilities")
        if ab is not None:
            for a in ab.tags():
                label = ui_text(a.get("name"))
                if label and label not in self.abilities:
                    self.abilities.append(label)
        self.do_not_list = bool(cfg.get_bool("do_not_list", False))
        self._gender_types: dict[str, UnitType | None] = {}
        self._variations: dict[str, UnitType | None] = {}

    def __repr__(self) -> str:
        return f"<UnitType {self.id} L{self.level}>"

    @property
    def variation_ids(self) -> list[str]:
        return [v.get("variation_id", "") or "" for v in self.cfg.tags("variation")]

    def gender_type(self, gender: str) -> UnitType:
        """The ``[male]``/``[female]`` sub-type, or self when there is none."""
        if gender not in self._gender_types:
            sub = self.cfg.first(gender)
            built = None
            if sub is not None:
                var = (
                    inherit_from(sub, self.cfg) if sub.get_bool("inherit", True) else sub.deepcopy()
                )
                var.items = [
                    i
                    for i in var.items
                    if not (isinstance(i, Tag) and i.name in ("male", "female"))
                ]
                built = UnitType(var)
            self._gender_types[gender] = built
        return self._gender_types[gender] or self

    def variation(self, variation_id: str) -> UnitType:
        """The ``[variation]`` sub-type, or self when there is none."""
        if not variation_id:
            return self
        if variation_id not in self._variations:
            built = None
            for v in self.cfg.tags("variation"):
                if v.get("variation_id") == variation_id:
                    var = (
                        inherit_from(v, self.cfg) if v.get_bool("inherit", False) else v.deepcopy()
                    )
                    var.items = [
                        i
                        for i in var.items
                        if not (isinstance(i, Tag) and i.name in ("variation", "male", "female"))
                    ]
                    if not var.get("id"):
                        var.set("id", self.id)
                    built = UnitType(var)
                    break
            self._variations[variation_id] = built
        return self._variations[variation_id] or self

    def for_unit(self, gender: str = "male", variation: str = "") -> UnitType:
        """Engine order: ``get_gender_unit_type(gender).get_variation(variation)``."""
        return self.gender_type(gender).variation(variation)


class UnitDatabase:
    def __init__(self) -> None:
        self.types: dict[str, UnitType] = {}
        self.races: dict[str, Race] = {}
        self.global_traits: list[Tag] = []
        self.known_traits: dict[str, Tag] = {}  # every trait definition seen, by id

    def add_units_tag(self, units: Tag) -> None:
        """Add the children of a preprocessed ``[units]`` tag."""
        raw: dict[str, Tag] = {}
        for t in units.tags("unit_type"):
            tid = t.get("id")
            if tid:
                raw[tid] = t
        for r in units.tags("race"):
            race = Race.from_tag(r)
            self.races[race.id] = race
            for tr in race.traits:
                self._know(tr)
        for tr in units.tags("trait"):
            self.global_traits.append(tr)
            self._know(tr)
        # resolve [base_unit] (recursively, guarding against cycles)
        resolved: dict[str, Tag] = {}

        def resolve(tid: str, stack: tuple[str, ...] = ()) -> Tag:
            if tid in resolved:
                return resolved[tid]
            cfg = raw[tid]
            bu = cfg.first("base_unit")
            base_id = bu.get("id") if bu is not None else None
            if base_id and base_id not in stack and (base_id in raw or base_id in self.types):
                base_cfg = (
                    resolve(base_id, (*stack, tid)) if base_id in raw else self.types[base_id].cfg
                )
                cfg = inherit_from(cfg, base_cfg)
            resolved[tid] = cfg
            return cfg

        for tid in raw:
            ut = UnitType(resolve(tid))
            self.types[tid] = ut
            for tr in ut.traits:
                self._know(tr)

    def add_trait_definitions(self, traits: list[Tag]) -> None:
        for tr in traits:
            self._know(tr)

    def _know(self, trait: Tag) -> None:
        tid = trait.get("id")
        if tid and tid not in self.known_traits:
            self.known_traits[tid] = trait

    def get(self, type_id: str) -> UnitType | None:
        return self.types.get(type_id)

    def race_of(self, ut: UnitType) -> Race | None:
        return self.races.get(ut.race)

    def available_traits(self, ut: UnitType) -> list[Tag]:
        """Traits a unit of this type can get (global + race + type), deduplicated."""
        race = self.race_of(ut)
        traits: list[Tag] = []
        if race is None or not race.ignore_global_traits:
            traits += self.global_traits
        if race is not None and not ut.ignore_race_traits:
            traits += race.traits
        traits += ut.traits
        seen, out = set(), []
        for tr in traits:
            tid = tr.get("id")
            if tid and tid not in seen:
                seen.add(tid)
                out.append(tr)
        return out

    def num_traits(self, ut: UnitType) -> int:
        if ut.num_traits is not None:
            return ut.num_traits
        race = self.race_of(ut)
        return race.num_traits if race else 0
