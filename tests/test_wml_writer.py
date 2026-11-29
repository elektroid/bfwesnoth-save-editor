# SPDX-License-Identifier: GPL-2.0-or-later
import pytest

from bwes_editor.wml import Document, Tag, parse, translatable, write
from bwes_editor.wml.model import Attribute
from bwes_editor.wml.values import engine_types_as_string

# Written the way the 1.18 engine writes a save (tabs, sorted attributes,
# #textdomain at column 0, multi-part strings, trailing blank line).
ENGINE_STYLE = '''\
version="1.18.7"
abbrev="EI"
campaign="Eastern_Invasion"
version="1.18.7"
[snapshot]
\tcan_end_turn=yes
\tturn_at=12
\t[side]
\t\tgold=-4
\t\t[unit]
\t\t\tid="Mage-158"
#textdomain wesnoth-units
\t\t\tlanguage_name=_"White Mage"
\t\t\tname="Rotharvan"
\t\t\t[modifications]
#textdomain wesnoth-help
\t\t\t\tdescription=_"Line one
line two with ""quotes""" +
#textdomain wesnoth-ei
\t\t\t\t\t_" second part" +
\t\t\t\t\t" plain"
\t\t\t[/modifications]
\t\t[/unit]
\t[/side]
[/snapshot]

'''


def test_engine_style_text_round_trips_exactly():
    assert write(parse(ENGINE_STYLE)) == ENGINE_STYLE


def test_textdomain_line_only_when_domain_changes():
    doc = Document(Tag(""))
    for name in ("a", "b"):
        doc.root.append(Attribute(name, translatable("x", "wesnoth-ei")))
    doc.root.append(Attribute("c", translatable("y", "wesnoth")))
    assert write(doc) == ('#textdomain wesnoth-ei\na=_"x"\nb=_"x"\n#textdomain wesnoth\nc=_"y"\n')


def test_repeated_textdomain_line_is_kept():
    # the engine's writer resets its domain at each top-level chunk and may restate
    # the domain that a reader still has in effect (seen in EI-Soradoc's snapshot)
    text = (
        "#textdomain wesnoth-ei\n"
        'a=_"one"\n'
        "[snapshot]\n"
        "#textdomain wesnoth-ei\n"
        '\tname=_"Soradoc"\n'
        '\tnext=_"two"\n'
        "[/snapshot]\n"
    )
    assert write(parse(text)) == text
    # it belongs to the value right below it only
    text2 = '#textdomain wesnoth-ei\na=_"one"\n#textdomain wesnoth-ei\nb=1\nc=_"two"\n'
    assert write(parse(text2)) == '#textdomain wesnoth-ei\na=_"one"\nb=1\nc=_"two"\n'


def test_default_domain_needs_no_textdomain_line():
    doc = Document(Tag(""))
    doc.root.append(Attribute("a", translatable("x", "wesnoth")))
    assert write(doc) == 'a=_"x"\n'


def test_set_spells_values_like_the_engine():
    t = Tag("unit")
    t.set("hitpoints", 36)
    t.set("resting", True)
    t.set("name", "Rotharvan")
    t.set("moves", "5")  # numeric strings are re-typed and written bare
    t.set("x", "015")  # ...unless they don't round-trip as numbers
    t.set("ratio", 0.5)
    t.set("whole", 2.0)
    assert write(Document(t)) == (
        'hitpoints=36\nmoves=5\nname="Rotharvan"\nratio=0.5\nresting=yes\nwhole=2\nx="015"\n'
    )


def test_set_inserts_new_keys_sorted_before_child_tags():
    t = parse("[u]\n\tb=1\n\td=1\n\t[status]\n\t[/status]\n[/u]\n").root.first("u")
    t.set("c", 1)
    t.set("z", 1)
    t.set("a", 1)
    names = [i.name for i in t.items]
    assert names == ["a", "b", "c", "d", "z", "status"]


def test_set_updates_every_duplicate_and_none_removes():
    r = parse('version="1.18.7"\na=1\nversion="1.18.7"\n').root
    r.set("version", "1.18.8")
    assert [a.value for a in r.attrs() if a.name == "version"] == ["1.18.8", "1.18.8"]
    r.set("version", None)
    assert "version" not in r
    assert r.get("a") == "1"


def test_set_rejects_unsupported_types():
    with pytest.raises(TypeError):
        Tag("t").set("k", [1, 2])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("value", "is_string"),
    [
        ("", True),
        ("yes", False),
        ("no", False),
        ("true", False),
        ("false", False),
        ("Yes", True),
        ("0", False),
        ("42", False),
        ("-5", False),
        ("+5", True),
        ("007", True),
        ("1.5", False),
        ("0.1234567", True),  # prints back as 0.123457
        ("1e5", True),
        ("1.18.7", True),
        ("d6f38abc", True),
        ("-3000000000", True),  # below int range, prints back as -3e+09
        ("18446744073709551615", False),  # unsigned long long max
        ("18446744073709551616", True),
        (" 5", True),
        ("5 ", True),
        ("1_000", True),
    ],
)
def test_engine_value_typing(value, is_string):
    assert engine_types_as_string(value) is is_string
