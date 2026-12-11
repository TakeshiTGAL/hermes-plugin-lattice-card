"""Success text for one page of PBE cards."""

from __future__ import annotations

from decimal import Decimal

LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
DOI_URL = "https://doi.org/10.1088/2515-7639/ae6620"
CREDIT = (
    "Credit to Alexandria.\n"
    f"License: {LICENSE_URL}\n"
    "Changes: this reply quotes selected fields and omits the rest.\n"
    f"DOI: {DOI_URL}"
)


def strip_input(text: str) -> str:
    """Drop a stored Input line so the cache does not keep what someone typed."""
    if text.startswith("Input: "):
        _line, sep, rest = text.partition("\n")
        if sep:
            return rest
    return text


def with_input(text: str, shown: str) -> str:
    """Put this call's typed text on the Input line."""
    return f"Input: {shown}\n{strip_input(text)}"


def hull_line(token: str | None) -> str:
    if token is None:
        return "null"
    return f"{token} eV/atom above the computed hull"


def _card_block(index: int, card: dict) -> str:
    return "\n".join(
        [
            f"{index}.",
            f"id: {card['id']}",
            f"descriptive formula: {card['descriptive']}",
            f"reduced formula: {card['reduced']}",
            f"space group: {card['space_group']}",
            f"elements: {card['elements']}",
            f"element count: {card['nelements']}",
            f"sites: {card['sites']}",
            f"XC functional: {card['xc']}",
            f"hull: {hull_line(card['hull'])}",
        ]
    )


def _zero_hull(cards: list[dict]) -> bool:
    for card in cards:
        token = card["hull"]
        if token is None:
            continue
        if Decimal(token) == 0:
            return True
    return False


def _dft() -> list[str]:
    return [
        "These entries are DFT calculations.",
        "An experimental structure is outside this reply.",
    ]


def formula_reply(
    shown_input: str,
    reduced: str,
    cards: list[dict],
    *,
    more: bool,
    total: int | None,
) -> str:
    lines = [
        f"Input: {shown_input}",
        f"Reduced formula sent: {reduced}",
    ]
    if not cards:
        lines.append("Matching PBE entries: 0")
        lines.append("Database size is not the match count.")
        lines.extend(_dft())
        lines.append(CREDIT)
        return "\n".join(lines)
    lines.append(f"PBE entries on this page: {len(cards)}")
    if more and total is None:
        lines.append("Further entries exist. The server did not give a total.")
    elif more:
        lines.append(f"Server total: {total}")
        lines.append("Further entries exist.")
    else:
        lines.append(f"Server total: {len(cards)}")
        lines.append("Further entries: no.")
    lines.append("Database size is not the match count.")
    lines.append("Page order: ascending computed hull distance.")
    if _zero_hull(cards):
        lines.append("A value of 0 is the lowest-energy shape in this PBE calculation.")
    if len(cards) == 1:
        lines.append("One PBE entry is listed.")
    else:
        lines.append("This page has more than one PBE entry.")
    lines.extend(_dft())
    lines.append("")
    lines.append("\n\n".join(_card_block(i, card) for i, card in enumerate(cards, 1)))
    lines.append("")
    lines.append(CREDIT)
    return "\n".join(lines)


def id_reply(shown_input: str, entry_id: str, card: dict) -> str:
    lines = [
        f"Input: {shown_input}",
        f"Entry id requested: {entry_id}",
        "One PBE entry is listed.",
        "Database size is not the match count.",
    ]
    if _zero_hull([card]):
        lines.append("A value of 0 is the lowest-energy shape in this PBE calculation.")
    lines.extend(_dft())
    lines.append("")
    lines.append(_card_block(1, card))
    lines.append("")
    lines.append(CREDIT)
    return "\n".join(lines)
