"""Turn one query into one reply. The network call is injectable."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import cachestore, client, messages, query, reply
from .safe_write import WriteRefused

_INT = re.compile(r"^(?:0|[1-9]\d*)$")
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_TEXT = re.compile(r"^[^\r\n]{1,200}$")
_ELEMENT = re.compile(r"^[A-Z][a-z]?$")
_FORBIDDEN = frozenset(
    {
        "cartesian_site_positions",
        "species_at_sites",
        "lattice_vectors",
        "species",
        "chemical_formula_hill",
        "_alexandria_band_gap",
        "band_gap",
        "energy",
        "forces",
    }
)


class _Fail(Exception):
    def __init__(self, payload: dict):
        self.payload = payload
        super().__init__(payload.get("error_type", "fail"))


def _loads(body: bytes):
    if not isinstance(body, (bytes, bytearray)) or len(body) > client.MAX_BYTES:
        raise _Fail(messages.too_large() if isinstance(body, (bytes, bytearray)) else messages.not_json())
    try:
        text = bytes(body).decode("utf-8")
    except UnicodeError:
        raise _Fail(messages.not_json())
    try:
        return json.loads(text, parse_int=lambda token: ("i", token), parse_float=lambda token: ("f", token))
    except json.JSONDecodeError:
        raise _Fail(messages.not_json())


def _int_token(value) -> str | None:
    if isinstance(value, bool) or not isinstance(value, tuple) or len(value) != 2:
        return None
    kind, token = value
    if kind != "i" or not isinstance(token, str) or _INT.fullmatch(token) is None:
        return None
    return token


def _number_token(value) -> str | None:
    if isinstance(value, bool) or not isinstance(value, tuple) or len(value) != 2:
        return None
    kind, token = value
    if kind not in {"i", "f"} or not isinstance(token, str) or _NUMBER.fullmatch(token) is None:
        return None
    return token


def _show(value, *, empty_ok: bool = False) -> str:
    if value is None:
        return "null"
    if not isinstance(value, str) or _TEXT.fullmatch(value) is None:
        raise _Fail(messages.bad_field())
    if value == "" and not empty_ok:
        raise _Fail(messages.bad_field())
    return value


def _request(kind: str, key: str) -> tuple[str, list[tuple[str, str]]]:
    if kind == "id":
        if query.ID_RE.fullmatch(key) is None:
            raise _Fail(messages.bad_query())
        return f"/pbe/v1/structures/{key}", [("response_fields", client.FIELDS)]
    if query.FORMULA_RE.fullmatch(key) is None:
        raise _Fail(messages.bad_query())
    return "/pbe/v1/structures", [
        ("filter", f'chemical_formula_reduced="{key}"'),
        ("page_limit", "3"),
        ("sort", "_alexandria_hull_distance"),
        ("response_fields", client.FIELDS),
    ]


def _card(entry: dict, *, expect_id: str | None) -> dict:
    if not isinstance(entry, dict):
        raise _Fail(messages.bad_field())
    if _FORBIDDEN.intersection(entry):
        raise _Fail(messages.bad_field())
    if entry.get("type") not in (None, "structures"):
        raise _Fail(messages.bad_field())
    attrs = entry.get("attributes")
    if not isinstance(attrs, dict) or _FORBIDDEN.intersection(attrs):
        raise _Fail(messages.bad_field())
    entry_id = entry.get("id")
    if not isinstance(entry_id, str) or query.ID_RE.fullmatch(entry_id) is None:
        raise _Fail(messages.bad_field())
    if expect_id is not None and entry_id != expect_id:
        raise _Fail(messages.id_mismatch())
    reduced = attrs.get("chemical_formula_reduced")
    if not isinstance(reduced, str) or query.FORMULA_RE.fullmatch(reduced) is None:
        raise _Fail(messages.missing_formula())
    descriptive = attrs.get("chemical_formula_descriptive")
    if "chemical_formula_descriptive" not in attrs:
        descriptive_text = "null"
    else:
        descriptive_text = _show(descriptive)
    elements = attrs.get("elements")
    if not isinstance(elements, list) or not elements or len(elements) > 8:
        raise _Fail(messages.bad_field())
    shown_elements: list[str] = []
    for item in elements:
        if not isinstance(item, str) or _ELEMENT.fullmatch(item) is None:
            raise _Fail(messages.bad_field())
        shown_elements.append(item)
    nelements = _int_token(attrs.get("nelements"))
    sites = _int_token(attrs.get("nsites"))
    if nelements is None or sites is None:
        raise _Fail(messages.bad_field())
    if "_alexandria_space_group" not in attrs or attrs.get("_alexandria_space_group") is None:
        space_group = "null"
    else:
        space_group = _int_token(attrs.get("_alexandria_space_group"))
        if space_group is None:
            raise _Fail(messages.bad_field())
    if "_alexandria_xc_functional" not in attrs or attrs.get("_alexandria_xc_functional") is None:
        xc = "null"
    else:
        xc = _show(attrs.get("_alexandria_xc_functional"))
    if "_alexandria_hull_distance" not in attrs or attrs.get("_alexandria_hull_distance") is None:
        hull = None
    else:
        hull = _number_token(attrs.get("_alexandria_hull_distance"))
        if hull is None:
            raise _Fail(messages.bad_field())
    return {
        "id": entry_id,
        "descriptive": descriptive_text,
        "reduced": reduced,
        "space_group": space_group,
        "elements": ", ".join(shown_elements),
        "nelements": nelements,
        "sites": sites,
        "xc": xc,
        "hull": hull,
    }


def _meta(obj: dict) -> tuple[bool, int | None]:
    if "errors" in obj and obj["errors"] not in (None, []):
        raise _Fail(messages.bad_field())
    meta = obj.get("meta")
    if not isinstance(meta, dict):
        raise _Fail(messages.bad_field())
    more = meta.get("more_data_available")
    if not isinstance(more, bool):
        raise _Fail(messages.bad_field())
    if "data_returned" not in meta or meta.get("data_returned") is None:
        returned = None
    else:
        token = _int_token(meta.get("data_returned"))
        if token is None:
            raise _Fail(messages.bad_field())
        returned = int(token)
    return more, returned


def _ascending(cards: list[dict]) -> None:
    if len(cards) < 2:
        return
    previous: Decimal | None = None
    for card in cards:
        token = card["hull"]
        if token is None:
            raise _Fail(messages.unsorted())
        current = Decimal(token)
        if previous is not None and current < previous:
            raise _Fail(messages.unsorted())
        previous = current


def _counts(length: int, more: bool, returned: int | None) -> int | None:
    if more and returned is None:
        return None
    if more and returned is not None and returned >= length:
        return returned
    if not more and (returned is None or returned == length):
        return length
    raise _Fail(messages.count_mismatch())


def interpret(kind: str, key: str, shown_input: str, body: bytes) -> str:
    obj = _loads(body)
    if not isinstance(obj, dict) or "data" not in obj:
        raise _Fail(messages.not_json())
    more, returned = _meta(obj)
    data = obj["data"]
    if kind == "id":
        if data is None and returned == 0 and more is False:
            raise _Fail(messages.missing_id())
        if isinstance(data, list) or not isinstance(data, dict):
            raise _Fail(messages.bad_field())
        if more or (returned is not None and returned != 1):
            raise _Fail(messages.count_mismatch())
        card = _card(data, expect_id=key)
        return reply.id_reply(shown_input, key, card)
    if not isinstance(data, list):
        raise _Fail(messages.bad_field())
    if len(data) > 3:
        raise _Fail(messages.too_many())
    if len(data) == 0:
        if more or (returned is not None and returned != 0):
            raise _Fail(messages.count_mismatch())
        return reply.formula_reply(shown_input, key, [], more=False, total=0)
    total = _counts(len(data), more, returned)
    cards = [_card(item, expect_id=None) for item in data]
    _ascending(cards)
    return reply.formula_reply(shown_input, key, cards, more=more, total=total)


def _storage_dir() -> Path | None:
    try:
        from plugins.plugin_storage import plugin_data_dir
    except Exception:
        return None
    try:
        path = plugin_data_dir("lattice-card")
    except Exception:
        return None
    if isinstance(path, Path):
        return path
    return None


def lookup(raw: str, *, fetch=None, directory: Path | None = None, day: str | None = None) -> str:
    """One reply. A bad query does not call fetch and does not touch the cache."""
    parsed = query.classify(raw)
    if parsed is None:
        return messages.render(messages.bad_query())
    kind, key = parsed
    shown = raw.strip()
    if day is None:
        day = datetime.now(timezone.utc).date().isoformat()
    store = directory if directory is not None else _storage_dir()
    if store is not None:
        try:
            cached = cachestore.read_reply(store, kind, key, day)
        except (OSError, RecursionError):
            cached = None
        if cached is not None:
            return reply.with_input(cached, shown)
    if fetch is None:
        fetch = client.fetch
    path, params = _request(kind, key)
    try:
        status, body = fetch(path, params)
    except client.HttpFailure as exc:
        return messages.render(messages.for_kind(exc.kind))
    except Exception:
        return messages.render(messages.network())
    if isinstance(status, int) and 300 <= status < 400:
        return messages.render(messages.redirect())
    if status != 200:
        return messages.render(messages.http_status())
    try:
        text = interpret(kind, key, shown, body)
    except _Fail as exc:
        return messages.render(exc.payload)
    except Exception:
        return messages.render(messages.network())
    if store is not None:
        try:
            cachestore.write_reply(store, kind, key, day, reply.strip_input(text))
        except (OSError, WriteRefused):
            pass
    return text
