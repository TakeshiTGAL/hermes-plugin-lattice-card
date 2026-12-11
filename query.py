"""Reduce a chemical formula, or accept one agm entry id (agm and nine digits)."""

from __future__ import annotations

import math
import re

# IUPAC one-letter symbols. A following lowercase letter is not a one-letter symbol.
ONE = frozenset("HBCNOFPSKVYIWU")
TWO = frozenset(
    {
        "He", "Li", "Be", "Ne", "Na", "Mg", "Al", "Si", "Cl", "Ar",
        "Ca", "Sc", "Ti", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
        "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Zr", "Nb",
        "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb",
        "Te", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm", "Sm",
        "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu", "Hf",
        "Ta", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi",
        "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th", "Pa", "Np", "Pu",
        "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr", "Rf",
        "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl",
        "Mc", "Lv", "Ts", "Og",
    }
)
FORMULA_RE = re.compile(r"^(?:[A-Z][a-z]?\d*){1,8}$")
ID_RE = re.compile(r"^agm\d{9}$")
MAX_LEN = 40
MAX_ELEMENTS = 8


def parse_formula(text: str) -> str | None:
    """Return the reduced formula, or None when the text is not one formula."""
    if not isinstance(text, str) or text == "" or len(text) > MAX_LEN:
        return None
    if any(ch.isspace() for ch in text):
        return None
    counts: dict[str, int] = {}
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if not ch.isascii() or not ch.isupper():
            return None
        nxt = text[i + 1] if i + 1 < n else ""
        if nxt.isascii() and nxt.islower():
            symbol = text[i : i + 2]
            if symbol not in TWO:
                return None
            i += 2
        else:
            symbol = ch
            if symbol not in ONE:
                return None
            i += 1
        start = i
        while i < n and text[i] in "0123456789":
            i += 1
        if start == i:
            count = 1
        else:
            token = text[start:i]
            if token[0] == "0":
                return None
            count = int(token)
        if symbol in counts or len(counts) >= MAX_ELEMENTS:
            return None
        counts[symbol] = count
    if not counts:
        return None
    divisor = 0
    for count in counts.values():
        divisor = math.gcd(divisor, count)
    parts: list[str] = []
    for symbol in sorted(counts):
        reduced = counts[symbol] // divisor
        parts.append(symbol if reduced == 1 else f"{symbol}{reduced}")
    result = "".join(parts)
    if FORMULA_RE.fullmatch(result) is None:
        return None
    return result


def classify(raw: str) -> tuple[str, str] | None:
    """Return ('formula', reduced) or ('id', id). None means no request."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text == "" or len(text) > MAX_LEN or any(ch.isspace() for ch in text):
        return None
    if ID_RE.fullmatch(text):
        return ("id", text)
    reduced = parse_formula(text)
    if reduced is None:
        return None
    return ("formula", reduced)
