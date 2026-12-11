"""One GET to the PBE structures path. Redirects and proxy variables are not used."""

from __future__ import annotations

import http.client
import re
import socket
import ssl
from urllib.parse import urlencode, urlsplit

ORIGIN = "https://alexandria.icams.rub.de"
DATA_TIMEOUT = 30
MAX_BYTES = 65536
FIELDS = (
    "chemical_formula_reduced,chemical_formula_descriptive,elements,nelements,"
    "nsites,_alexandria_space_group,_alexandria_xc_functional,_alexandria_hull_distance"
)
_REAL_HOST = "alexandria.icams.rub.de"
_LOOPBACK = frozenset({"127.0.0.1", "localhost"})
_PATH_RE = re.compile(r"^/pbe/v1/structures(?:/agm\d{9})?$")


class HttpFailure(Exception):
    def __init__(self, kind: str):
        self.kind = kind
        super().__init__(kind)


def fetch(path: str, params: list[tuple[str, str]] | None = None) -> tuple[int, bytes]:
    """Return (status, body) for one request. ORIGIN is read on each call."""
    timeout = DATA_TIMEOUT
    limit = MAX_BYTES
    parts = urlsplit(ORIGIN)
    host = parts.hostname or ""
    if parts.username or parts.password or parts.path not in ("", "/"):
        raise HttpFailure("network")
    if parts.scheme == "https" and host == _REAL_HOST:
        port = parts.port or 443
        use_tls = True
    elif parts.scheme == "http" and host in _LOOPBACK and parts.port:
        port = parts.port
        use_tls = False
    else:
        raise HttpFailure("network")
    if _PATH_RE.fullmatch(path) is None or "/pbesol" in path:
        raise HttpFailure("network")
    query = urlencode(params or [])
    target = path if query == "" else path + "?" + query
    headers = {
        "Accept": "application/json",
        "User-Agent": "lattice-card/0.1",
        "Connection": "close",
    }
    conn = None
    try:
        if use_tls:
            conn = http.client.HTTPSConnection(
                host, port, timeout=timeout, context=ssl.create_default_context()
            )
        else:
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.request("GET", target, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        if 300 <= status < 400:
            raise HttpFailure("redirect")
        if status != 200:
            raise HttpFailure("http_status")
        declared = resp.getheader("Content-Length")
        if declared is not None:
            try:
                size = int(declared)
            except ValueError:
                raise HttpFailure("network")
            if size > limit:
                raise HttpFailure("too_large")
        chunks: list[bytes] = []
        total = 0
        while True:
            block = resp.read(8192)
            if not block:
                break
            total += len(block)
            if total > limit:
                raise HttpFailure("too_large")
            chunks.append(block)
        return status, b"".join(chunks)
    except HttpFailure:
        raise
    except (socket.timeout, TimeoutError):
        raise HttpFailure("timeout")
    except Exception:
        raise HttpFailure("network")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
