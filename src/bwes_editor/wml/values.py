# SPDX-License-Identifier: GPL-2.0-or-later
"""How the engine spells a value when it writes it.

Mirrors ``config_attribute_value::operator=`` (1.18 ``src/config_attribute_value.cpp``):
assigning a string re-types it, and only strings stay quoted on write. Booleans
and numbers are written bare.
"""

from __future__ import annotations

import math

from .model import Part, PartKind

_ULL_MAX = 2**64 - 1
_INT_MIN = -(2**31)


def _cpp_double_str(d: float) -> str:
    """``std::ostream << double`` with default flags (same as printf ``%g``)."""
    if math.isnan(d):
        return "-nan" if math.copysign(1.0, d) < 0 else "nan"
    return format(d, "g")


def _strtod_full(s: str) -> float | None:
    """``strtod`` that must consume the whole string. Approximates glibc."""
    if not s or s[0].isspace() or "_" in s:
        # strtod skips leading space, but the result then can't round-trip;
        # Python accepts '_' digit separators, which strtod does not.
        return None
    try:
        return float(s)
    except ValueError:
        return None


def engine_types_as_string(s: str) -> bool:
    """True when the engine keeps ``s`` as a string, so writes it quoted."""
    if s == "":
        return True
    if s in ("yes", "no", "true", "false"):
        return False
    d = _strtod_full(s)
    if d is None:
        return True
    # Integer types are tried first and must round-trip through iostreams exactly.
    if d > 0.0:
        if s.isdigit() and str(int(s)) == s and int(s) <= _ULL_MAX:
            return False
    else:
        body = s[1:] if s.startswith("-") else s
        if body.isdigit() and str(int(s)) == s and int(s) >= _INT_MIN:
            return False
    # Otherwise a double, but only if it prints back identically.
    return _cpp_double_str(d) != s


def _format_number(v: float) -> str:
    # operator=(double) stores integral values as integers.
    if math.isfinite(v) and v == int(v) and (_INT_MIN <= v <= _ULL_MAX):
        return str(int(v))
    return _cpp_double_str(v)


def parts_for(value: str | int | float | bool) -> list[Part]:
    """Parts for a freshly assigned, non-translatable value."""
    if isinstance(value, bool):
        return [Part("yes" if value else "no", PartKind.BARE)]
    if isinstance(value, int):
        return [Part(str(value), PartKind.BARE)]
    if isinstance(value, float):
        return [Part(_format_number(value), PartKind.BARE)]
    if not isinstance(value, str):
        raise TypeError(f"unsupported WML value type: {type(value).__name__}")
    kind = PartKind.QUOTED if engine_types_as_string(value) else PartKind.BARE
    return [Part(value, kind)]


def translatable(text: str, textdomain: str) -> list[Part]:
    """Parts for a translatable string, e.g. ``_"Gweddry"`` in ``wesnoth-ei``."""
    return [Part(text, PartKind.QUOTED, translatable=True, textdomain=textdomain)]
