"""Acceptance checks for Lattice Card. Expectations come from the fake body."""

from __future__ import annotations

import asyncio
import json
import math
import random
import re
import socket
import subprocess
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

import lattice_card_pkg.client as client
import lattice_card_pkg.messages as messages
import lattice_card_pkg.query as query
import lattice_card_pkg.service as service
import lattice_card_pkg.tools as tools
from lattice_card_pkg import disclosure

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "recorded_asga_sorted.json"
BANNED_REPLY = (
    "only crystal",
    "diamond",
    "Fm-3m",
    "stable",
    "recommended",
    "metal",
    "experimentally",
    "ICSD",
    "measured",
    "does not exist",
    "University",
    "most stable",
)


def sockets_blocked() -> bool:
    probe = socket.socket()
    try:
        probe.connect(("127.0.0.1", 9))
    except RuntimeError:
        return True
    except OSError:
        return False
    finally:
        probe.close()
    return False


def fields(**over) -> str:
    base = {
        "chemical_formula_reduced": '"Si"',
        "chemical_formula_descriptive": '"Si1"',
        "elements": '["Si"]',
        "nelements": "1",
        "nsites": "2",
        "_alexandria_space_group": "14",
        "_alexandria_xc_functional": '"gga_x_pbe + gga_c_pbe"',
        "_alexandria_hull_distance": "0.1",
    }
    base.update(over)
    parts = []
    for key, raw in base.items():
        if raw is None:
            continue
        parts.append(json.dumps(key) + ":" + raw)
    return ",".join(parts)


def entry(entry_id: str, **over) -> str:
    return (
        '{"id":'
        + json.dumps(entry_id)
        + ',"type":"structures","attributes":{'
        + fields(**over)
        + "}}"
    )


def page(entries: list[str], *, more: bool = False, returned: str = "null", available: str = "100") -> bytes:
    data = "[" + ",".join(entries) + "]"
    flag = "true" if more else "false"
    return (
        '{"data":'
        + data
        + ',"meta":{"data_available":'
        + available
        + ',"data_returned":'
        + returned
        + ',"more_data_available":'
        + flag
        + '},"links":{"next":"https://alexandria.icams.rub.de/pbe/v1/structures?page_offset=3"}}'
    ).encode()


def single(entry_json: str, *, more: bool = False, returned: str = "1", available: str = "100") -> bytes:
    flag = "true" if more else "false"
    return (
        '{"data":'
        + entry_json
        + ',"meta":{"data_available":'
        + available
        + ',"data_returned":'
        + returned
        + ',"more_data_available":'
        + flag
        + "}}"
    ).encode()


def run(raw: str, body, tmp_path: Path, day: str = "2026-12-10"):
    calls = []

    def fetch(path, params):
        calls.append((path, list(params or [])))
        if isinstance(body, Exception):
            raise body
        if callable(body):
            return body(path, params, calls)
        return (200, body)

    reply = service.lookup(raw, fetch=fetch, directory=tmp_path, day=day)
    return reply, calls


def param(calls, name: str) -> str | None:
    for key, value in calls[0][1]:
        if key == name:
            return value
    return None


def assert_clean(reply: str) -> None:
    for word in BANNED_REPLY:
        assert word not in reply


def test_formula_is_reduced_page_limit_three(tmp_path):
    cases = [("GaAs", "AsGa"), ("AsGa", "AsGa"), ("Si", "Si"), ("Si2", "Si"), ("Fe2O3", "Fe2O3"), ("NaCl", "ClNa")]
    for raw, reduced in cases:
        reply, calls = run(raw, page([entry("agm000000001", **{"chemical_formula_reduced": json.dumps(reduced)})]), tmp_path / raw)
        assert calls[0][0] == "/pbe/v1/structures"
        assert param(calls, "page_limit") == "3"
        assert param(calls, "filter") == f'chemical_formula_reduced="{reduced}"'
        assert param(calls, "response_fields") == client.FIELDS
        assert "HAS" not in param(calls, "filter")
        assert "page_offset" not in str(calls)
    si, si_calls = run("Si", page([entry("agm000000001")]), tmp_path / "onlysi")
    assert "Si2" not in param(si_calls, "filter")
    assert "Reduced formula sent: Si" in si


def test_page_returns_up_to_three_cards(tmp_path):
    entries = [
        entry("agm000000011", **{"_alexandria_space_group": "11", "_alexandria_hull_distance": "0.1"}),
        entry("agm000000012", **{"_alexandria_space_group": "12", "_alexandria_hull_distance": "0.2", "chemical_formula_descriptive": '"Si2"'}),
        entry("agm000000013", **{"_alexandria_space_group": "227", "_alexandria_hull_distance": "0.3", "chemical_formula_descriptive": '"Si4"'}),
    ]
    reply, calls = run("Si", page(entries, more=True, returned="null"), tmp_path)
    assert reply.count("\nid: ") == 3
    assert "space group: 11" in reply and "space group: 12" in reply and "space group: 227" in reply
    assert "This page has more than one PBE entry." in reply
    assert "One PBE entry is listed." not in reply
    assert_clean(reply)
    assert "diamond" not in reply.lower()
    four = [entry(f"agm00000020{i}", **{"_alexandria_hull_distance": f"0.{i}"}) for i in range(1, 5)]
    denied, _ = run("Si", page(four), tmp_path / "four")
    assert "more than three" in denied
    for i in range(1, 5):
        assert f"agm00000020{i}" not in denied


def test_does_not_send_raw_formula(tmp_path):
    reply, calls = run("GaAs", page([], returned="0"), tmp_path)
    assert param(calls, "filter") == 'chemical_formula_reduced="AsGa"'
    assert "GaAs" not in param(calls, "filter")
    assert "Matching PBE entries: 0" in reply
    assert "does not exist" not in reply.lower()
    assert "gallium" not in reply.lower()
    assert_clean(reply)


def test_stoichiometry_is_reduced_not_element_set(tmp_path):
    _, oxide = run("Fe2O3", page([]), tmp_path / "a")
    _, mono = run("FeO", page([]), tmp_path / "b")
    _, silica = run("SiO2", page([]), tmp_path / "c")
    assert param(oxide, "filter") == 'chemical_formula_reduced="Fe2O3"'
    assert param(mono, "filter") == 'chemical_formula_reduced="FeO"'
    assert param(oxide, "filter") != param(mono, "filter")
    assert param(silica, "filter") == 'chemical_formula_reduced="O2Si"'
    assert "HAS" not in param(silica, "filter")


def test_element_token_case(tmp_path):
    expect = {"Co": "Co", "CO": "CO", "Si": "Si", "SI": "IS"}
    for raw, reduced in expect.items():
        _, calls = run(raw, page([]), tmp_path / raw)
        assert param(calls, "filter") == f'chemical_formula_reduced="{reduced}"'
    assert query.parse_formula("SI") == "IS"
    assert query.parse_formula("CO") == "CO"


def test_id_is_exact_path(tmp_path):
    wanted = "agm000000042"
    body = single(entry(wanted, **{"chemical_formula_reduced": '"Si"', "_alexandria_hull_distance": "0.2"}))
    reply, calls = run(wanted, body, tmp_path)
    assert calls[0][0] == f"/pbe/v1/structures/{wanted}"
    assert param(calls, "filter") is None
    assert param(calls, "sort") is None
    assert param(calls, "page_limit") is None
    assert param(calls, "response_fields") == client.FIELDS
    assert f"id: {wanted}" in reply
    assert "Page order:" not in reply
    other = single(entry("agm000000099"))
    mismatch, mismatch_calls = run(wanted, other, tmp_path / "bad")
    assert "does not match" in mismatch
    assert "agm000000099" not in mismatch
    assert len(mismatch_calls) == 1
    array = page([entry(wanted)])
    denied, _ = run(wanted, array, tmp_path / "array")
    assert "id: " not in denied
    assert wanted not in denied or "No card" in denied
    for bad in ("agm12345678", "agm1234567890", "agmabcdefghi"):
        text, calls = run(bad, page([]), tmp_path / bad)
        assert calls == []
        assert "No request was sent" in text


def test_missing_id_is_not_a_type_error(tmp_path):
    body = b'{"data":null,"meta":{"data_available":5,"data_returned":0,"more_data_available":false}}'
    reply, calls = run("agm999999999", body, tmp_path)
    assert len(calls) == 1
    assert calls[0][0] == "/pbe/v1/structures/agm999999999"
    assert "There is no entry for that id." in reply
    assert "Search with a chemical formula." in reply
    assert "unexpected type" not in reply
    assert "Matching PBE entries: 0" not in reply
    assert "does not exist" not in reply
    again, calls = run("agm999999999", body, tmp_path)
    assert len(calls) == 1
    typed, _ = run(
        "agm999999999",
        b'{"data":null,"meta":{"data_available":5,"data_returned":1,"more_data_available":false}}',
        tmp_path / "typed",
    )
    assert "unexpected type" in typed
    assert "There is no entry for that id." not in typed


def test_reject_bad_query_before_http(tmp_path):
    samples = [
        "",
        "   ",
        "(H2O)",
        "Fe2+",
        "Zz",
        "A" * 41,
        "HHeLiBeBCNOF",
        '"Si"',
        "fe2o3",
        "Fe01",
        "Fe0",
        "NaClNa",
        "Fe2 O3",
        "Si),page_limit=0",
        "Si AND O",
        "elements HAS Si",
    ]
    for sample in samples:
        text, calls = run(sample, page([]), tmp_path / "reject")
        assert calls == []
        assert "No request was sent" in text
    assert query.parse_formula("HHeLiBeBCNO") == "BBeCHHeLiNO"


def test_database_size_is_not_match_count(tmp_path):
    sentinel = "4242424242"
    reply, _ = run("Si", page([], returned="0", available=sentinel), tmp_path)
    assert "Matching PBE entries: 0" in reply
    assert sentinel not in reply
    assert "Database size is not the match count." in reply
    assert "crystal" not in reply.lower() or "PBE" in reply
    raw = FIXTURE.read_bytes()
    recorded, calls = run("GaAs", raw, tmp_path / "recorded")
    available = re.search(br'"data_available":(\d+)', raw).group(1).decode()
    assert available not in recorded
    assert len(calls) == 1
    assert "page_offset" not in calls[0][0]
    assert all(key != "page_offset" for key, _ in calls[0][1])


def test_count_comes_from_page_not_database_size(tmp_path):
    two = [
        entry("agm000000201", **{"_alexandria_hull_distance": "0.1"}),
        entry("agm000000202", **{"_alexandria_hull_distance": "0.2", "chemical_formula_descriptive": '"Si2"'}),
    ]
    reply, _ = run("Si", page(two, more=False, returned="null", available="888888"), tmp_path / "a")
    assert "Server total: 2" in reply
    assert "888888" not in reply
    reply, _ = run("Si", page(two, more=False, returned="2", available="888888"), tmp_path / "b")
    assert "Server total: 2" in reply
    three = two + [entry("agm000000203", **{"_alexandria_hull_distance": "0.3"})]
    reply, _ = run("Si", page(three, more=True, returned="null", available="888888"), tmp_path / "c")
    assert "Further entries exist. The server did not give a total." in reply
    assert "Server total:" not in reply
    assert "Matching PBE entries: 0" not in reply
    reply, _ = run("Si", page(three, more=True, returned="12"), tmp_path / "d")
    assert "Server total: 12" in reply
    assert "Further entries exist." in reply
    denied, _ = run("Si", page(two, more=False, returned="1"), tmp_path / "e")
    assert "does not match" in denied
    assert "agm000000201" not in denied
    denied, _ = run("Si", page(three, more=True, returned="2"), tmp_path / "f")
    assert "does not match" in denied
    assert "Server total: 2" not in denied


def test_empty_page_is_zero_matches(tmp_path):
    first, _ = run(
        "Si",
        page([entry("agm000000301", **{"_alexandria_hull_distance": "0.0"})], returned="1"),
        tmp_path,
        day="2026-12-10",
    )
    assert "id: agm000000301" in first
    empty, calls = run("FeO", page([], more=False, returned="null"), tmp_path, day="2026-12-10")
    assert "Matching PBE entries: 0" in empty
    assert "Reduced formula sent: FeO" in empty
    assert "agm000000301" not in empty
    assert "space group: 0" not in empty
    assert calls and "page_offset" not in str(calls)
    assert_clean(empty)


def test_space_group_number_is_not_a_symbol(tmp_path):
    reply, _ = run("Si", page([entry("agm000000401", **{"_alexandria_space_group": "225"})]), tmp_path / "a")
    assert "space group: 225" in reply
    assert "Fm-3m" not in reply
    missing, _ = run(
        "Si",
        page([entry("agm000000402", **{"_alexandria_space_group": None})]),
        tmp_path / "b",
    )
    assert "id: agm000000402" in missing
    assert "space group: null" in missing
    assert "space group: 0" not in missing
    null_sg, _ = run(
        "Si",
        page([entry("agm000000403", **{"_alexandria_space_group": "null"})]),
        tmp_path / "c",
    )
    assert "space group: null" in null_sg
    assert "space group: 0" not in null_sg
    for bad in ('"Fm-3m"', "225.0", "true"):
        denied, _ = run(
            "Si",
            page([entry("agm000000404", **{"_alexandria_space_group": bad})]),
            tmp_path / bad,
        )
        assert "unexpected type" in denied
        assert "Fm-3m" not in denied
        assert "agm000000404" not in denied


def test_reply_says_dft_not_experiment(tmp_path):
    reply, _ = run("Si", page([entry("agm000000501")]), tmp_path / "a")
    assert "gga_x_pbe + gga_c_pbe" in reply
    assert "These entries are DFT calculations." in reply
    assert "An experimental structure is outside this reply." in reply
    assert "experimentally" not in reply
    assert "ICSD" not in reply
    assert "measured" not in reply
    null_xc, _ = run(
        "Si",
        page([entry("agm000000502", **{"_alexandria_xc_functional": "null"})]),
        tmp_path / "b",
    )
    xc_line = next(line for line in null_xc.splitlines() if line.startswith("XC functional:"))
    assert xc_line == "XC functional: null"
    assert "experiment" not in xc_line.lower()


def test_descriptive_formula_is_quoted(tmp_path):
    reply, _ = run(
        "GaAs",
        page([entry("agm000000601", **{
            "chemical_formula_reduced": '"AsGa"',
            "chemical_formula_descriptive": '"Ga1 As1"',
            "elements": '["As","Ga"]',
            "nelements": "2",
        })]),
        tmp_path / "a",
    )
    assert "Input: GaAs" in reply
    assert "Reduced formula sent: AsGa" in reply
    assert "descriptive formula: Ga1 As1" in reply
    assert "wrong" not in reply.lower()
    assert "incorrect" not in reply.lower()
    pair, _ = run(
        "Si",
        page([
            entry("agm000000611", **{"chemical_formula_descriptive": '"Si1"', "_alexandria_hull_distance": "0.1"}),
            entry("agm000000612", **{"chemical_formula_descriptive": '"Si4"', "_alexandria_hull_distance": "0.4"}),
        ]),
        tmp_path / "b",
    )
    assert "descriptive formula: Si1" in pair
    assert "descriptive formula: Si4" in pair
    assert "PBE entries on this page: 2" in pair


def test_hull_distance_is_quoted(tmp_path):
    zero, _ = run(
        "Si",
        page([entry("agm000000701", **{"_alexandria_hull_distance": "0.0"})], returned="1"),
        tmp_path / "z",
    )
    assert "hull: 0.0 eV/atom above the computed hull" in zero
    assert "A value of 0 is the lowest-energy shape in this PBE calculation." in zero
    assert "experiment" not in zero.split("hull: 0.0", 1)[1].splitlines()[0]
    empty_hull, _ = run(
        "Si",
        page([entry("agm000000702", **{"_alexandria_hull_distance": "null"})], returned="1"),
        tmp_path / "n",
    )
    assert "hull: null" in empty_hull
    assert "hull: 0" not in empty_hull
    assert "above the computed hull" not in empty_hull
    third, _ = run(
        "Si",
        page([entry("agm000000703", **{"_alexandria_hull_distance": "0.32"})], returned="1"),
        tmp_path / "t",
    )
    assert "hull: 0.32 eV/atom above the computed hull" in third
    assert "lowest-energy" not in third


def test_unsorted_hull_is_not_called_hull_order(tmp_path):
    denied, _ = run(
        "Si",
        page([
            entry("agm000000801", **{"_alexandria_hull_distance": "0.5"}),
            entry("agm000000802", **{"_alexandria_hull_distance": "0.1"}),
        ]),
        tmp_path / "a",
    )
    assert "not in ascending hull distance" in denied
    assert "Page order:" not in denied
    assert "agm000000801" not in denied
    tied, _ = run(
        "Si",
        page([
            entry("agm000000811", **{"_alexandria_hull_distance": "0.0"}),
            entry("agm000000812", **{"_alexandria_hull_distance": "0.0", "chemical_formula_descriptive": '"Si2"'}),
        ], returned="2"),
        tmp_path / "b",
    )
    assert "Page order: ascending computed hull distance." in tied
    assert "id: agm000000811" in tied and "id: agm000000812" in tied
    nulls, _ = run(
        "Si",
        page([
            entry("agm000000821", **{"_alexandria_hull_distance": "null"}),
            entry("agm000000822", **{"_alexandria_hull_distance": "0.1"}),
        ]),
        tmp_path / "c",
    )
    assert "Page order:" not in nulls
    assert "agm000000821" not in nulls


def test_reply_carries_license_and_order(tmp_path):
    reply, calls = run(
        "Si",
        page([
            entry("agm000000901", **{"_alexandria_hull_distance": "0.1"}),
            entry("agm000000902", **{"_alexandria_hull_distance": "0.2"}),
        ], more=True, returned="null"),
        tmp_path,
    )
    assert "Credit to Alexandria." in reply
    assert reply.index("Credit to Alexandria.") < reply.index("https://creativecommons.org/licenses/by/4.0/")
    assert reply.index("https://creativecommons.org/licenses/by/4.0/") < reply.index("omits the rest")
    assert "https://creativecommons.org/licenses/by/4.0/" in reply
    assert "omits the rest" in reply
    assert "https://doi.org/10.1088/2515-7639/ae6620" in reply
    assert "Page order: ascending computed hull distance." in reply
    assert param(calls, "sort") == "_alexandria_hull_distance"
    assert "recommended" not in reply.lower()
    assert "university" not in reply.lower()
    assert_clean(reply)
    ids = [line.split(": ", 1)[1] for line in reply.splitlines() if line.startswith("id: ")]
    assert ids == ["agm000000901", "agm000000902"]


def test_links_next_is_not_followed(tmp_path):
    raw = FIXTURE.read_bytes()
    reply, calls = run("AsGa", raw, tmp_path)
    assert len(calls) == 1
    assert calls[0][0] == "/pbe/v1/structures"
    assert "page_offset" not in json.dumps(calls)
    ids = re.findall(br'"id":"(agm\d{9})"', raw)
    hulls = re.findall(br'"_alexandria_hull_distance":([^,}\]]+)', raw)
    groups = re.findall(br'"_alexandria_space_group":([^,}\]]+)', raw)
    shown = [line.split(": ", 1)[1] for line in reply.splitlines() if line.startswith("id: ")]
    assert shown == [item.decode() for item in ids]
    for token in hulls:
        assert token.decode() in reply
    for token in groups:
        assert f"space group: {token.decode()}" in reply
    assert "University" not in reply
    assert "Ruhr" not in reply
    assert Decimal(hulls[0].decode()) <= Decimal(hulls[1].decode()) <= Decimal(hulls[2].decode())


def test_http_error_body_is_not_a_crystal(tmp_path):
    token = "UNIQUE400TOKEN"
    body = ('{"detail":"' + token + ' quartz","data":null}').encode()
    reply, calls = run("Si", lambda path, params, seen: (400, body), tmp_path / "a")
    assert len(calls) == 1
    assert token not in reply
    assert "Matching PBE entries: 0" not in reply
    assert "HTTP 200" in reply
    html = b"<html><title>502</title><p>BAD502TOKEN quartz</p></html>"
    reply, _ = run("Si", lambda path, params, seen: (502, html), tmp_path / "b")
    assert "BAD502TOKEN" not in reply
    assert "quartz" not in reply
    moved = b"<html>MOVED301TOKEN</html>"
    reply, _ = run("Si", lambda path, params, seen: (301, moved), tmp_path / "c")
    assert "redirect" in reply
    assert "MOVED301TOKEN" not in reply
    missing, second = run("Si", lambda path, params, seen: (404, b'{"id":"agm000000000"}'), tmp_path / "d")
    assert "Matching PBE entries: 0" not in missing
    assert "agm000000000" not in missing
    again, calls = run("Si", lambda path, params, seen: (200, page([], returned="0")), tmp_path / "e")
    blob = json.dumps(calls)
    assert token not in blob
    assert "Matching PBE entries: 0" in again


def test_filter_characters_never_interpolated(tmp_path):
    text, calls = run("Si),page_limit=0", page([]), tmp_path / "a")
    assert calls == []
    assert "No request was sent" in text
    token = "REUSED400DETAIL"
    first, _ = run("Si", lambda path, params, seen: (400, token.encode()), tmp_path / "b")
    assert token not in first
    _second, calls = run("Fe2O3", page([], returned="0"), tmp_path / "b", day="2026-12-11")
    assert token not in json.dumps(calls)
    assert param(calls, "filter") == 'chemical_formula_reduced="Fe2O3"'
    assert query.FORMULA_RE.fullmatch("Fe2O3")
    assert query.ID_RE.fullmatch("agm000000001")


def test_cache_success_only_until_next_utc_day(tmp_path):
    store = tmp_path / "plugin-data" / "lattice-card"
    plugins = tmp_path / "plugins" / "lattice-card"
    plugins.mkdir(parents=True)
    body = page([entry("agm000000111", **{"_alexandria_hull_distance": "0.2"})], returned="1")
    first, calls = run("GaAs", body, store, day="2026-12-10")
    assert len(calls) == 1
    assert first.startswith("Input: GaAs\n")
    second, calls = run("AsGa", body, store, day="2026-12-10")
    assert calls == []
    assert second.startswith("Input: AsGa\n")
    assert second.split("\n", 1)[1] == first.split("\n", 1)[1]
    from lattice_card_pkg import cachestore

    kept = store / cachestore.cache_name("formula", "AsGa", "2026-12-10")
    assert kept.is_file()
    third, calls = run("Ga2As2", body, store, day="2026-12-11")
    assert len(calls) == 1
    assert third.startswith("Input: Ga2As2\n")
    assert "Input: GaAs" not in third
    assert third.split("\n", 1)[1] == first.split("\n", 1)[1]
    assert "descriptive formula: Si1" in third
    assert not kept.exists()
    fresh_name = cachestore.cache_name("formula", "AsGa", "2026-12-11")
    stored = json.loads((store / fresh_name).read_text(encoding="utf-8"))
    assert stored["reply"].startswith("Input:") is False
    assert "GaAs" not in stored["reply"].split("Input:", 1)[0]
    empty, calls = run("FeO", page([], returned="0"), store, day="2026-12-10")
    assert "Matching PBE entries: 0" in empty
    again, calls = run("FeO", page([entry("agm000000222")]), store, day="2026-12-10")
    assert calls == []
    assert "agm000000222" not in again
    bad_store = tmp_path / "bad-day"
    denied, calls = run("Si", lambda path, params, seen: (400, b"CACHE400TOKEN"), bad_store, day="2026-12-10")
    assert "CACHE400TOKEN" not in denied
    assert list(bad_store.glob("*.json")) == []
    retry, calls = run("Si", page([], returned="0"), bad_store, day="2026-12-10")
    assert len(calls) == 1
    assert "Matching PBE entries: 0" in retry
    from lattice_card_pkg import cachestore

    broken = store / cachestore.cache_name("formula", "AsGa", "2026-12-10")
    broken.write_text("{not json", encoding="utf-8")
    fresh, calls = run("GaAs", body, store, day="2026-12-10")
    assert "{not json" not in fresh
    assert len(calls) == 1
    assert "id: agm000000111" in fresh
    assert list(plugins.iterdir()) == []
    outside = tmp_path / "outside.txt"
    outside.write_text("SECRET_CACHE_TEXT", encoding="utf-8")
    link_dir = tmp_path / "link-dir"
    link_dir.mkdir()
    name = next(store.glob("*.json")).name
    planted = link_dir / name
    planted.symlink_to(outside)
    linked, calls = run("GaAs", body, link_dir, day="2026-12-12")
    assert "SECRET_CACHE_TEXT" not in linked
    assert outside.read_text(encoding="utf-8") == "SECRET_CACHE_TEXT"
    assert len(calls) == 1
    real = tmp_path / "real-cache"
    real.mkdir()
    alias = tmp_path / "alias-cache"
    alias.symlink_to(real)
    via_link, _ = run("Si", page([], returned="0"), alias, day="2026-12-10")
    assert "Matching PBE entries: 0" in via_link
    assert list(real.iterdir()) == []
    assert str(alias) not in via_link
    assert str(real) not in via_link


def test_timeout_constant_is_thirty():
    assert client.DATA_TIMEOUT == 30
    assert client.MAX_BYTES == 65536


def test_timeout_and_size_are_failures(tmp_path, monkeypatch):
    assert client.DATA_TIMEOUT == 30
    text = entry("agm000001001")
    text = text.replace(
        '"_alexandria_hull_distance":0.1}',
        '"_alexandria_hull_distance":0.1,"cartesian_site_positions":[[9,8,7]],"_alexandria_band_gap":9.87,"chemical_formula_hill":"Si9"}',
    )
    denied, _ = run("Si", page([text]), tmp_path / "coords")
    assert "unexpected type" in denied or "larger than 64" in denied or "not a JSON" in denied
    assert "9.87" not in denied
    assert "Si9" not in denied
    assert "agm000001001" not in denied
    if sockets_blocked():
        return
    _socket_timeout_and_size(tmp_path, monkeypatch)


def _socket_timeout_and_size(tmp_path, monkeypatch):
    def once(handler):
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]

        def serve():
            conn, _addr = sock.accept()
            try:
                handler(conn)
            finally:
                conn.close()
                sock.close()

        thread = threading.Thread(target=serve)
        thread.start()
        return port, thread

    def read_headers(conn):
        data = b""
        conn.settimeout(5)
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        return data

    monkeypatch.setattr(client, "DATA_TIMEOUT", 0.4)
    seen = {}

    def stall(conn):
        read_headers(conn)
        time.sleep(1.0)
        conn.settimeout(1)
        try:
            seen["after"] = conn.recv(64)
        except OSError as exc:
            seen["after"] = type(exc).__name__

    port, thread = once(stall)
    monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{port}")
    try:
        client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
        raised = None
    except client.HttpFailure as exc:
        raised = exc.kind
    thread.join(2)
    assert raised == "timeout"
    assert seen.get("after") == b""

    monkeypatch.setattr(client, "DATA_TIMEOUT", 30)

    def slow_ok(conn):
        read_headers(conn)
        time.sleep(1.5)
        body = page([entry("agm000001111", **{"_alexandria_hull_distance": "0.2"})], returned="1")
        head = (
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\nConnection: close\r\n\r\n"
            + body
        )
        conn.sendall(head)

    port, thread = once(slow_ok)
    monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{port}")
    status, blob = client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
    thread.join(3)
    assert status == 200 and b"agm000001111" in blob

    def big(conn):
        read_headers(conn)
        body = b"A" * 70000
        head = (
            b"HTTP/1.1 200 OK\r\nContent-Length: "
            + str(len(body)).encode()
            + b"\r\nConnection: close\r\n\r\n"
        )
        conn.sendall(head + body)

    port, thread = once(big)
    monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{port}")
    try:
        client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
        kind = ""
    except client.HttpFailure as exc:
        kind = exc.kind
    thread.join(3)
    assert kind == "too_large"
    mapped = messages.render(messages.for_kind(kind))
    assert "AAA" not in mapped

    def pause(conn):
        read_headers(conn)
        time.sleep(35)

    port, thread = once(pause)
    monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{port}")
    started = time.monotonic()
    try:
        client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
        kind = ""
    except client.HttpFailure as exc:
        kind = exc.kind
    elapsed = time.monotonic() - started
    thread.join(6)
    assert kind == "timeout"
    assert elapsed >= 29


def test_redirect_is_not_followed(tmp_path, monkeypatch):
    html = b"<html>REDIRECT_HTML_TOKEN</html>"
    reply, calls = run("Si", lambda path, params, seen: (301, html), tmp_path)
    assert len(calls) == 1
    assert "redirect" in reply
    assert "REDIRECT_HTML_TOKEN" not in reply
    try:
        client.fetch("/pbesol/v1/structures", None)
        assert False
    except client.HttpFailure as exc:
        assert exc.kind == "network"
    monkeypatch.setattr(client, "ORIGIN", "http://alexandria.icams.rub.de")
    try:
        client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
        assert False
    except client.HttpFailure as exc:
        assert exc.kind == "network"
    if sockets_blocked():
        return
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append(self.path)
            location = getattr(self.server, "location", None)
            if location:
                self.send_response(301)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b"SECOND_HOST_TOKEN"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    def launch():
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.hits = []
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        return server, thread

    other, other_thread = launch()
    origin, origin_thread = launch()
    for scheme in ("http", "https"):
        origin.hits.clear()
        other.hits.clear()
        origin.location = f"{scheme}://127.0.0.1:{other.server_address[1]}/pbe/v1/structures"
        monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{origin.server_address[1]}")
        try:
            client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
            kind = ""
        except client.HttpFailure as exc:
            kind = exc.kind
        assert kind == "redirect"
        assert len(origin.hits) == 1
        assert other.hits == []
    origin.shutdown()
    other.shutdown()
    origin.server_close()
    other.server_close()
    origin_thread.join(2)
    other_thread.join(2)


def test_proxy_environment_is_not_used(tmp_path, monkeypatch):
    if sockets_blocked():
        return
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits += 1
            body = page([], returned="0")
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.hits = 0
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "http_proxy",
        "https_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
        "ftp_proxy",
    ):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setattr(client, "ORIGIN", f"http://127.0.0.1:{server.server_address[1]}")
    status, _body = client.fetch("/pbe/v1/structures", [("response_fields", client.FIELDS)])
    server.shutdown()
    server.server_close()
    thread.join(2)
    assert status == 200
    assert server.hits == 1


def test_error_text_has_no_env_values(tmp_path, monkeypatch):
    monkeypatch.setenv("LATTICE_CARD_SENTINEL", "SENTINEL-VALUE-91")
    reply, _ = run("Si", lambda path, params, seen: (_ for _ in ()).throw(RuntimeError("SENTINEL-VALUE-91 at /secret")), tmp_path)
    assert "SENTINEL-VALUE-91" not in reply
    assert "/secret" not in reply
    assert "RuntimeError" not in reply
    denied = tools.lattice_card({"query": "Zz"}, task_id="SENTINEL-VALUE-91")
    assert "SENTINEL-VALUE-91" not in denied
    assert "No request was sent" in denied


def test_no_approval_prompt():
    source = ""
    for path in ROOT.glob("*.py"):
        source += path.read_text(encoding="utf-8")
    for banned in (
        "request_tool_approval",
        "register_command",
        "pre_llm_call",
        "subprocess",
        "os.environ",
        "Path.home",
        ".hermes",
        "is_async=True",
        "register_hook",
    ):
        assert banned not in source
    # The one skill is a static SKILL.md. No other register_skill call exists.
    assert source.count("register_skill") == 1
    assert source.count('ctx.register_skill(\n            "lattice-card",') == 1
    # skills/ holds exactly the one SKILL.md, and the call names that file.
    files = sorted(p.relative_to(ROOT / "skills").as_posix() for p in (ROOT / "skills").rglob("*") if p.is_file())
    assert files == ["lattice-card/SKILL.md"]
    assert '"skills" / "lattice-card" / "SKILL.md"' in source
    assert "def lattice_card" in (ROOT / "tools.py").read_text(encoding="utf-8")
    assert len(tools.schemas.ALL_SCHEMAS) == 1
    assert tools.schemas.ALL_SCHEMAS[0]["name"] == "lattice_card"


def test_handler_runs_off_the_event_loop(tmp_path, monkeypatch):
    def slow(path, params):
        time.sleep(0.3)
        return (200, page([], returned="0"))

    monkeypatch.setattr(client, "fetch", slow)
    monkeypatch.setattr(service, "_storage_dir", lambda: tmp_path)
    marks = []

    async def main():
        task = asyncio.create_task(asyncio.to_thread(tools.lattice_card, {"query": "Si"}))
        await asyncio.sleep(0.05)
        marks.append("loop")
        return await task

    reply = asyncio.run(main())
    assert marks == ["loop"]
    assert "Matching PBE entries: 0" in reply


def test_extra_arguments_do_not_change_the_url(tmp_path, monkeypatch):
    seen = {}

    def fake(path, params):
        seen["path"] = path
        seen["params"] = list(params)
        return (200, page([], returned="0"))

    monkeypatch.setattr(client, "fetch", fake)
    monkeypatch.setattr(service, "_storage_dir", lambda: tmp_path)
    reply = tools.lattice_card({"query": "Si", "page_limit": "0", "filter": "nope"}, user="x")
    assert "Matching PBE entries: 0" in reply
    assert seen["params"] == [
        ("filter", 'chemical_formula_reduced="Si"'),
        ("page_limit", "3"),
        ("sort", "_alexandria_hull_distance"),
        ("response_fields", client.FIELDS),
    ]
    assert "nope" not in json.dumps(seen)


def test_disclosure_facts_present():
    text = disclosure.TEXT
    assert text.index("Disclosure —") == text.rindex("Disclosure —")
    assert text.split("Disclosure —")[0].rstrip().endswith(".")
    assert "Disclosure:" not in text
    assert "Unofficial" not in text
    assert not text.split("Disclosure —", 1)[0].__contains__("Alexandria")
    required = [
        "alexandria.icams.rub.de",
        "/pbe/v1",
        "no API key",
        "built on the Alexandria database",
        "reduced formula",
        "at most three",
        "when the server says the page holds every match",
        "one matching entry",
        "DFT",
        "experimental structure is outside",
        "CC BY 4.0",
        "10.1088/2515-7639/ae6620",
        "https://creativecommons.org/licenses/by/4.0/",
        "every surface",
        "gateway",
        "hermes tools",
        "plugin-data/lattice-card",
        "no cron job",
        "no other host",
        "hull distance",
        "ascending hull distance",
        "30 seconds",
        "links.next",
    ]
    for item in required:
        assert item in text
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    yaml_text = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    assert text in readme
    assert text in yaml_text
    assert "host process" not in text
    assert "private module" not in text
    assert "tests/" not in text
    assert "register()" not in text
    clauses = [c.strip() for c in re.split(r";|(?<=[a-z0-9)\"'])\.\s+(?=[A-Z\"])", text.split("Disclosure —", 1)[1]) if c.strip()]
    lens = sorted(len(c.split()) for c in clauses)
    med = lens[len(lens) // 2]
    short = sum(1 for n in lens if n <= 3) / len(lens)
    assert not (len(clauses) >= 8 and med <= 6 and short >= 0.2)
    assert len(text) <= 3000


def test_product_name():
    yaml_text = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert re.search(r"^name:\s*lattice-card\s*$", yaml_text, re.M)
    assert "# Lattice Card" in readme
    assert "hermes" not in "# Lattice Card"
    assert "built on the Alexandria database" in disclosure.TEXT
    for banned in ("alexandria", "aflow", "optimade"):
        assert re.search(r"^name:\s*" + banned + r"\s*$", yaml_text, re.M) is None
    desc = tools.schemas.LATTICE_CARD["description"]
    assert len(desc) <= 1024
    assert desc.startswith("Crystal space group for one formula.")
    assert len("Crystal space group for one formula.") <= 60


def test_source_has_no_side_channels():
    for path in ROOT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "os.environ" not in text
        assert "subprocess" not in text
        assert "cookie" not in text.lower()
        assert "Path.home" not in text
        assert ".hermes" not in text


def test_random_formulas_reduce():
    symbols = sorted(query.ONE) + sorted(query.TWO)
    rng = random.Random(20261210)
    checked = 0
    for _ in range(50):
        chosen = rng.sample(symbols, rng.randint(1, 8))
        counts = {sym: rng.randint(1, 3) for sym in chosen}
        factor = rng.randint(1, 3)
        parts = []
        for sym, count in counts.items():
            shown = count * factor
            parts.append(sym if shown == 1 else f"{sym}{shown}")
        rng.shuffle(parts)
        text = "".join(parts)
        assert len(text) <= 40
        divisor = 0
        scaled = {sym: count * factor for sym, count in counts.items()}
        for count in scaled.values():
            divisor = math.gcd(divisor, count)
        expected = []
        for sym in sorted(scaled):
            reduced = scaled[sym] // divisor
            expected.append(sym if reduced == 1 else f"{sym}{reduced}")
        assert query.parse_formula(text) == "".join(expected)
        checked += 1
    assert checked == 50
    for sym in symbols:
        assert query.parse_formula(sym) == sym


def test_recorded_shape_keeps_server_order(tmp_path):
    raw = FIXTURE.read_bytes()
    reply, calls = run("GaAs", raw, tmp_path)
    assert param(calls, "sort") == "_alexandria_hull_distance"
    assert param(calls, "page_limit") == "3"
    assert param(calls, "filter") == 'chemical_formula_reduced="AsGa"'
    assert "Page order: ascending computed hull distance." in reply
    assert "Further entries exist. The server did not give a total." in reply
    assert "Server total:" not in reply


def test_deep_cache_json_is_ignored(tmp_path):
    store = tmp_path / "deep"
    store.mkdir()
    from lattice_card_pkg import cachestore

    name = cachestore.cache_name("formula", "Si", "2026-12-10")
    (store / name).write_text('{"a":' * 1200 + "1" + "}" * 1200, encoding="utf-8")
    reply, calls = run("Si", page([], returned="0"), store, day="2026-12-10")
    assert len(calls) == 1
    assert "Matching PBE entries: 0" in reply
    assert "connection to the server failed" not in reply.lower()


def test_import_and_write_without_unix_open_flags(tmp_path):
    script = tmp_path / "flags_off.py"
    lines = [
        "import importlib.util, os, sys",
        "from pathlib import Path",
        "for name in ('O_DIRECTORY', 'O_NOFOLLOW'):",
        "    if hasattr(os, name):",
        "        delattr(os, name)",
        "root = Path(sys.argv[1])",
        "work = Path(sys.argv[2])",
        "work.mkdir(parents=True)",
        "pkg = 'lattice_card_pkg'",
        "spec = importlib.util.spec_from_file_location(pkg, root / '__init__.py', submodule_search_locations=[str(root)])",
        "module = importlib.util.module_from_spec(spec)",
        "module.__package__ = pkg",
        "module.__path__ = [str(root)]",
        "sys.modules[pkg] = module",
        "spec.loader.exec_module(module)",
        "import lattice_card_pkg.safe_write as sw",
        "import lattice_card_pkg.service as service",
        "print('IMPORT_OK')",
        "dest = work / 'dest'",
        "dest.mkdir()",
        "sw.write_bytes(dest, 'ok.txt', b'hello', create=True)",
        "if (dest / 'ok.txt').read_bytes() != b'hello':",
        "    raise SystemExit('plain write failed')",
        "outside = work / 'secret.txt'",
        "outside.write_bytes(b'keep')",
        "link = dest / 'link.txt'",
        "link.symlink_to(outside)",
        "try:",
        "    sw.write_bytes(dest, 'link.txt', b'pwned', create=True)",
        "    raise SystemExit('symlink write was allowed')",
        "except sw.WriteRefused:",
        "    pass",
        "if outside.read_bytes() != b'keep':",
        "    raise SystemExit('symlink was followed')",
        "try:",
        "    sw.write_bytes(dest, '../escaped.txt', b'nope', create=True)",
        "    raise SystemExit('escape was allowed')",
        "except sw.WriteRefused:",
        "    pass",
        "if (dest.parent / 'escaped.txt').exists():",
        "    raise SystemExit('wrote outside')",
        "real = work / 'real'",
        "real.mkdir()",
        "alias = work / 'alias'",
        "alias.symlink_to(real)",
        "body = b'{\"data\":[],\"meta\":{\"data_available\":1,\"data_returned\":0,\"more_data_available\":false}}'",
        "text = service.lookup('Si', fetch=lambda path, params: (200, body), directory=alias, day='2026-12-10')",
        "if 'Matching PBE entries: 0' not in text or list(real.iterdir()) or 'symlink' in text.lower():",
        "    raise SystemExit('symlink directory was not a silent miss')",
        "seen = {'n': 0}",
        "def fetch(path, params):",
        "    seen['n'] += 1",
        "    return (200, body)",
        "first = service.lookup('Si', fetch=fetch, directory=real, day='2026-12-10')",
        "second = service.lookup('Si2', fetch=fetch, directory=real, day='2026-12-10')",
        "if seen['n'] != 1 or not second.startswith('Input: Si2\\n') or not first.startswith('Input: Si\\n'):",
        "    raise SystemExit('cache input or write failed')",
        "print('WRITE_OK')",
    ]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script), str(ROOT), str(tmp_path / "work")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "IMPORT_OK" in proc.stdout
    assert "WRITE_OK" in proc.stdout
