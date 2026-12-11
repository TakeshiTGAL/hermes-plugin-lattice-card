"""Fixed English failure sentences. Each dict is the tool result shape."""

from __future__ import annotations


def render(body: dict) -> str:
    return body["message"] + " " + body["next_step"]


def bad_query() -> dict:
    return {
        "ok": False,
        "error_type": "bad_query",
        "message": "This query is not a chemical formula or an agm entry id (agm and nine digits). No request was sent.",
        "next_step": "Send a formula such as Si, or an id that starts with agm and nine digits.",
    }


def timeout() -> dict:
    return {
        "ok": False,
        "error_type": "timeout",
        "message": "The server sent no data for 30 seconds.",
        "next_step": "Wait, then send the same query again.",
    }


def too_large() -> dict:
    return {
        "ok": False,
        "error_type": "too_large",
        "message": "The response was larger than 64 KiB.",
        "next_step": "This tool stops instead of showing a partial card.",
    }


def http_status() -> dict:
    return {
        "ok": False,
        "error_type": "http_status",
        "message": "The server did not return HTTP 200.",
        "next_step": "This is not zero matches. Send the query again later.",
    }


def not_json() -> dict:
    return {
        "ok": False,
        "error_type": "not_json",
        "message": "The response was not a JSON list or one entry.",
        "next_step": "Nothing from that body is shown. Send the query again later.",
    }


def redirect() -> dict:
    return {
        "ok": False,
        "error_type": "redirect",
        "message": "The server returned a redirect.",
        "next_step": "This tool does not follow that redirect.",
    }


def too_many() -> dict:
    return {
        "ok": False,
        "error_type": "too_many",
        "message": "The page held more than three entries.",
        "next_step": "No card from that page is shown.",
    }


def count_mismatch() -> dict:
    return {
        "ok": False,
        "error_type": "count_mismatch",
        "message": "The reported count does not match this page.",
        "next_step": "No total is taken from the database-size field.",
    }


def id_mismatch() -> dict:
    return {
        "ok": False,
        "error_type": "id_mismatch",
        "message": "The returned id does not match the requested id.",
        "next_step": "No card is shown for that response.",
    }


def missing_formula() -> dict:
    return {
        "ok": False,
        "error_type": "missing_formula",
        "message": "An entry is missing its reduced formula.",
        "next_step": "No card from that page is shown.",
    }


def unsorted() -> dict:
    return {
        "ok": False,
        "error_type": "unsorted",
        "message": "The page is not in ascending hull distance.",
        "next_step": "This tool does not reorder the page and does not call it hull order.",
    }


def missing_id() -> dict:
    return {
        "ok": False,
        "error_type": "missing_id",
        "message": "There is no entry for that id.",
        "next_step": "Search with a chemical formula.",
    }


def bad_field() -> dict:
    return {
        "ok": False,
        "error_type": "bad_field",
        "message": "An entry field has an unexpected type.",
        "next_step": "No card from that page is shown.",
    }


def network() -> dict:
    return {
        "ok": False,
        "error_type": "network",
        "message": "The connection to the server failed.",
        "next_step": "Check the network, then send the same query again.",
    }


def for_kind(kind: str) -> dict:
    if kind == "timeout":
        return timeout()
    if kind == "too_large":
        return too_large()
    if kind == "http_status":
        return http_status()
    if kind == "not_json":
        return not_json()
    if kind == "redirect":
        return redirect()
    if kind == "too_many":
        return too_many()
    if kind == "count_mismatch":
        return count_mismatch()
    if kind == "id_mismatch":
        return id_mismatch()
    if kind == "missing_formula":
        return missing_formula()
    if kind == "unsorted":
        return unsorted()
    if kind == "missing_id":
        return missing_id()
    if kind == "bad_field":
        return bad_field()
    if kind == "bad_query":
        return bad_query()
    return network()
