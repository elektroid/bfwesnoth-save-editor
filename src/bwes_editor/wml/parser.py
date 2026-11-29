# SPDX-License-Identifier: GPL-2.0-or-later
"""WML parser (no preprocessor).

Follows the 1.18 engine's ``src/serialization/tokenizer.cpp`` and
``parser.cpp`` so values come out exactly as the game reads them, while
recording how each value was spelled so the writer can reproduce it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .model import (
    DEFAULT_TEXTDOMAIN,
    Attribute,
    Document,
    Part,
    PartKind,
    Tag,
)


class WMLParseError(ValueError):
    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"line {line}: {message}")
        self.message = message
        self.line = line


# Token types
_END, _LF, _STRING, _QSTRING, _RAW, _MISC, _DOMAIN = (
    "END",
    "LF",
    "STRING",
    "QSTRING",
    "RAW",
    "MISC",
    "DOMAIN",
)
_PUNCT = frozenset("[]/=,+_")

# One alternative per token kind; every character is matched by some branch.
# STRING: [A-Za-z0-9_$]+, except that a lone '_' not followed by [A-Za-z0-9_]
# is its own token (the translation marker), exactly like the engine.
_TOKEN_RE = re.compile(
    r"""
      (?P<space>[ \t]+)
    | (?P<comment>\#[^\n]*)
    | (?P<lf>\n)
    | (?P<qstring>"[^"]*(?:""[^"]*)*")
    | (?P<raw><<.*?>>)
    | (?P<string>(?:[A-Za-z0-9$]|_(?=[A-Za-z0-9_]))[A-Za-z0-9_$]*)
    | (?P<punct>[\[\]/=,+_])
    | (?P<unterminated>"|<<)
    | (?P<misc>.)
    """,
    re.VERBOSE | re.DOTALL,
)
_TEXTDOMAIN_RE = re.compile(r"#textdomain[ \t](.*)")


@dataclass(slots=True)
class _Token:
    type: str
    value: str
    line: int


def _tokenize(text: str) -> Iterator[_Token]:
    line = 1
    pos = 0
    n = len(text)
    match = _TOKEN_RE.match
    while pos < n:
        m = match(text, pos)
        assert m is not None  # the misc branch matches any character
        kind = m.lastgroup
        s = m.group()
        pos = m.end()
        if kind == "space":
            continue
        if kind == "lf":
            yield _Token(_LF, "\n", line)
            line += 1
        elif kind == "string":
            yield _Token(_STRING, s, line)
        elif kind == "punct":
            yield _Token(s, s, line)
        elif kind == "qstring":
            yield _Token(_QSTRING, s[1:-1].replace('""', '"'), line)
            line += s.count("\n")
        elif kind == "raw":
            yield _Token(_RAW, s[2:-2], line)
            line += s.count("\n")
        elif kind == "comment":
            d = _TEXTDOMAIN_RE.match(s)
            if d:
                yield _Token(_DOMAIN, d.group(1), line)
        elif kind == "unterminated":
            raise WMLParseError("Unterminated quoted string", line)
        else:
            yield _Token(_MISC, s, line)
    yield _Token(_END, "", line)


class _ValueBuilder:
    """Accumulates value segments like the engine's ``t_string_base`` buffer.

    Adjacent non-translatable text merges into one part; translatable
    strings stay separate parts with their own textdomain.
    """

    __slots__ = ("parts",)

    def __init__(self) -> None:
        self.parts: list[Part] = []

    def add_plain(self, text: str, kind: PartKind) -> None:
        last = self.parts[-1] if self.parts else None
        if last is not None and not last.translatable:
            last.text += text
            if last.kind is not kind:
                last.kind = PartKind.QUOTED
        else:
            self.parts.append(Part(text, kind))

    def add_translatable(self, text: str, domain: str, repeat: bool = False) -> None:
        self.parts.append(
            Part(text, PartKind.QUOTED, translatable=True, textdomain=domain, repeat_domain=repeat)
        )


class _Parser:
    def __init__(self, text: str) -> None:
        self._tokens = _tokenize(text.replace("\r", ""))  # the engine drops every '\r'
        self.domain = DEFAULT_TEXTDOMAIN
        self.repeated = False  # a '#textdomain' line restated the current domain
        self.tok = _Token(_END, "", 0)

    def next(self) -> _Token:
        # '#textdomain' comments are consumed while fetching the next token,
        # so the domain in effect is the one seen just before that token.
        for t in self._tokens:
            if t.type == _DOMAIN:
                self.repeated = t.value == self.domain
                self.domain = t.value
                continue
            self.tok = t
            return t
        return self.tok  # END repeats

    def error(self, message: str) -> None:
        raise WMLParseError(message, self.tok.line)

    # ---- grammar --------------------------------------------------------

    def parse(self) -> Document:
        root = Tag("")
        stack: list[Tag] = [root]
        trailing = 0  # newlines seen since the last item ended its line
        while True:
            t = self.next()
            if t.type == _LF:
                trailing += 1
            elif t.type == "[":
                self.repeated = False  # only kept for the value right below the line
                self._parse_element(stack)
                trailing = -1  # the tag line's own newline comes next
            elif t.type == _STRING:
                self._parse_variable(stack[-1])
                self.repeated = False
                trailing = 0  # the attribute consumed its own newline
            elif t.type == _END:
                break
            else:
                self.error(f"Unexpected characters at line start: {t.value!r}")
        if len(stack) > 1:
            self.error(f"Missing closing tag for tag [{stack[-1].name}]")
        return Document(root, max(trailing, 0))

    def _parse_element(self, stack: list[Tag]) -> None:
        t = self.next()
        if t.type == _STRING:  # [tag]
            tag = Tag(t.value)
            stack[-1].append(tag)
            self._close_bracket()
            stack.append(tag)
        elif t.type == "+":  # [+tag]: amend the last [tag] of the parent
            name = self._tag_name()
            self._close_bracket()
            parent = stack[-1]
            existing = parent.tags(name)
            tag = existing[-1] if existing else Tag(name)
            if not existing:
                parent.append(tag)
            stack.append(tag)
        elif t.type == "/":  # [/tag]
            name = self._tag_name()
            self._close_bracket()
            if len(stack) == 1:
                self.error(f"Unexpected closing tag [/{name}]")
            if stack[-1].name != name:
                self.error(f"Found invalid closing tag [/{name}] for tag [{stack[-1].name}]")
            stack.pop()
        else:
            self.error("Invalid tag name")

    def _tag_name(self) -> str:
        t = self.next()
        if t.type != _STRING:
            self.error("Invalid tag name")
        return t.value

    def _close_bracket(self) -> None:
        if self.next().type != "]":
            self.error("Unterminated [element] tag")

    def _parse_variable(self, cfg: Tag) -> None:
        # key names: STRING tokens (joined by a space), ',' separates several keys
        names = [""]
        while self.tok.type != "=":
            t = self.tok
            if t.type == _STRING:
                names[-1] = f"{names[-1]} {t.value}" if names[-1] else t.value
            elif t.type == ",":
                if not names[-1]:
                    self.error("Empty variable name")
                names.append("")
            else:
                self.error("Unexpected characters after variable name (expected , or =)")
            self.next()
        if not names[-1]:
            self.error("Empty variable name")

        current = 0
        buf = _ValueBuilder()
        ignore_newlines = False
        previous_string = False
        while True:
            t = self.next()
            tt = t.type
            if tt == ",":
                if current + 1 < len(names):
                    cfg.append(Attribute(names[current], buf.parts))
                    buf = _ValueBuilder()
                    current += 1
                else:
                    buf.add_plain(",", PartKind.BARE)
            elif tt == "_":
                t = self.next()
                if t.type in (_QSTRING, _RAW):
                    buf.add_translatable(t.value, self.domain, self.repeated)
                    self.repeated = False
                elif t.type in (_END, _LF):
                    buf.add_plain("_", PartKind.BARE)
                    break
                else:
                    buf.add_plain("_" + t.value, PartKind.BARE)
            elif tt == "+":
                ignore_newlines = True
                continue
            elif tt == _QSTRING:
                buf.add_plain(t.value, PartKind.QUOTED)
            elif tt == _RAW:
                buf.add_plain(t.value, PartKind.RAW)
            elif tt == _LF:
                if ignore_newlines:
                    continue
                break
            elif tt == _END:
                break
            else:  # STRING, MISC and stray punctuation are literal text
                if tt == _STRING and previous_string:
                    buf.add_plain(" ", PartKind.BARE)
                buf.add_plain(t.value, PartKind.BARE)
            previous_string = self.tok.type == _STRING
            ignore_newlines = False

        cfg.append(Attribute(names[current], buf.parts))
        for name in names[current + 1 :]:
            cfg.append(Attribute(name, [Part("", PartKind.QUOTED)]))


def parse(text: str) -> Document:
    """Parse WML text into a :class:`Document`."""
    return _Parser(text).parse()
