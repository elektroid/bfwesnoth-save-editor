# SPDX-License-Identifier: GPL-2.0-or-later
import pytest

from bwes_editor.wml import Attribute, PartKind, Tag, WMLParseError, parse


def root(text: str) -> Tag:
    return parse(text).root


def test_attributes_and_nested_tags():
    r = root(
        'version="1.18.7"\n'
        "[snapshot]\n\tturn_at=12\n\t[side]\n\t\tgold=33\n\t[/side]\n[/snapshot]\n"
    )
    assert r.get("version") == "1.18.7"
    snap = r.first("snapshot")
    assert snap is not None
    assert snap.get_int("turn_at") == 12
    assert r.find("snapshot/side").get_int("gold") == 33


def test_quoted_value_with_escaped_quotes_and_newlines():
    r = root('note="He said ""hi""\nsecond line"\n')
    assert r.get("note") == 'He said "hi"\nsecond line'


def test_bare_words_join_with_single_space_misc_without():
    # Engine: consecutive STRING tokens get one space, other characters glue on.
    r = root("a=two   words\nb=units/human-magi/white-mage.png\nc=-999\nd=a - b\n")
    assert r.get("a") == "two words"
    assert r.get("b") == "units/human-magi/white-mage.png"
    assert r.get("c") == "-999"
    assert r.get("d") == "a-b"


def test_value_kinds_are_recorded():
    r = root('a=1\nb="x"\nc=<<raw "text">>\n')
    assert r.attr("a").parts[0].kind is PartKind.BARE
    assert r.attr("b").parts[0].kind is PartKind.QUOTED
    c = r.attr("c")
    assert c.parts[0].kind is PartKind.RAW
    assert c.value == 'raw "text"'


def test_translatable_strings_take_the_current_textdomain():
    r = root(
        'plain="Gweddry"\n'
        "#textdomain wesnoth-units\n"
        'language_name=_"White Mage"\n'
        "[x]\n"
        '\tname=_"still units"\n'
        "[/x]\n"
    )
    assert not r.attr("plain").translatable
    ln = r.attr("language_name")
    assert ln.translatable
    assert ln.parts[0].textdomain == "wesnoth-units"
    assert r.first("x").attr("name").parts[0].textdomain == "wesnoth-units"


def test_default_textdomain_is_wesnoth():
    assert root('n=_"Easy"\n').attr("n").parts[0].textdomain == "wesnoth"


def test_multi_part_value_across_lines_and_domains():
    r = root('msg=_"Hello" +\n#textdomain wesnoth-ei\n\t_" world" +\n\t"!"\n')
    a = r.attr("msg")
    assert a.value == "Hello world!"
    assert [(p.text, p.translatable, p.textdomain) for p in a.parts] == [
        ("Hello", True, "wesnoth"),
        (" world", True, "wesnoth-ei"),
        ("!", False, None),
    ]


def test_adjacent_plain_parts_merge():
    a = root('k="a" + "b"\n').attr("k")
    assert len(a.parts) == 1
    assert a.value == "ab"


def test_comma_in_value_and_multi_assignment():
    r = root("recruit=Peasant,Spearman\nx,y=5,6\np,q,s=1\n")
    assert r.get("recruit") == "Peasant,Spearman"
    assert (r.get("x"), r.get("y")) == ("5", "6")
    assert (r.get("p"), r.get("q"), r.get("s")) == ("1", "", "")


def test_comments_are_skipped_and_hash_starts_a_comment_mid_value():
    r = root("# a comment\na=1 # trailing\nb=#ff0000\n")
    assert r.get("a") == "1"
    assert r.get("b") == ""


def test_hash_inside_quotes_is_literal():
    assert root('c="#ff0000"\n').get("c") == "#ff0000"


def test_duplicate_keys_are_kept_last_wins():
    r = root('version="1.18.7"\nabbrev="EI"\nversion="1.18.8"\n')
    assert [a.name for a in r.attrs()] == ["version", "abbrev", "version"]
    assert r.get("version") == "1.18.8"


def test_attributes_and_tags_stay_interleaved():
    r = root("a=1\n[t]\n[/t]\nb=2\n")
    assert [(type(i).__name__, i.name) for i in r.items] == [
        ("Attribute", "a"),
        ("Tag", "t"),
        ("Attribute", "b"),
    ]


def test_amend_tag_merges_into_last_tag_of_same_name():
    r = root("[u]\n\ta=1\n[/u]\n[u]\n\ta=2\n[/u]\n[+u]\n\tb=3\n[/u]\n")
    us = r.tags("u")
    assert len(us) == 2
    assert us[1].get("b") == "3"
    assert us[0].get("b") is None


def test_underscore_rules():
    # '_' followed by an identifier char is part of the word; alone it marks translation.
    r = root("a=_foo\nb=_ bar\nc=_\nd=_$x\n")
    assert r.get("a") == "_foo"
    assert r.get("b") == "_bar"
    assert r.get("c") == "_"
    assert r.get("d") == "_$x"


def test_carriage_returns_are_dropped():
    assert root('a="x\r\ny"\r\nb=2\r\n').get("a") == "x\ny"


def test_empty_value():
    r = root('a=\nb=""\n')
    assert r.get("a") == ""
    assert r.get("b") == ""


def test_trailing_blank_lines_are_counted():
    assert parse("[a]\n[/a]\n").trailing_newlines == 0
    assert parse("[a]\n[/a]\n\n").trailing_newlines == 1
    assert parse('k="v"\n\n\n').trailing_newlines == 2


@pytest.mark.parametrize(
    ("text", "message", "line"),
    [
        ("[a]\n[/b]\n", "invalid closing tag [/b] for tag [a]", 2),
        ("[a]\nx=1\n", "Missing closing tag for tag [a]", 3),
        ("[/a]\n", "Unexpected closing tag [/a]", 1),
        ('x=1\ny="never closed\n', "Unterminated quoted string", 2),
        ("[a\n", "Unterminated [element] tag", 1),
        ("= 5\n", "Unexpected characters at line start", 1),
    ],
)
def test_errors_report_line_numbers(text, message, line):
    with pytest.raises(WMLParseError) as exc:
        parse(text)
    assert message in exc.value.message
    assert exc.value.line == line


def test_attribute_value_property():
    assert Attribute("k").value == ""
