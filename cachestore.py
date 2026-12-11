"""Store one successful reply until the next UTC day. Failures are not stored."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from .safe_write import write_bytes

_NAME = re.compile(r"^[0-9a-f]{64}\.json$")


def cache_name(kind: str, key: str, day: str) -> str:
    digest = hashlib.sha256(f"{kind}\n{key}\n{day}".encode("utf-8")).hexdigest()
    return digest + ".json"


def _real_dir(root: Path) -> bool:
    try:
        info = Path(root).lstat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)


def _read_object(root: Path, name: str) -> dict | None:
    if _NAME.fullmatch(name) is None:
        return None
    path = Path(root) / name
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        try:
            named = path.lstat()
            held = os.fstat(fd)
        except OSError:
            return None
        if (
            stat.S_ISLNK(named.st_mode)
            or not stat.S_ISREG(named.st_mode)
            or not stat.S_ISREG(held.st_mode)
            or named.st_ino != held.st_ino
            or named.st_dev != held.st_dev
            or held.st_nlink != 1
        ):
            return None
        blob = os.read(fd, 65537)
    finally:
        os.close(fd)
    if len(blob) > 65536:
        return None
    try:
        obj = json.loads(blob.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        return None
    if not isinstance(obj, dict) or obj.get("ok") is not True:
        return None
    reply = obj.get("reply")
    if not isinstance(reply, str) or reply == "":
        return None
    return obj


def read_reply(root: Path, kind: str, key: str, day: str) -> str | None:
    """Return a stored reply. A symlink, a hard link, or a bad file is a miss."""
    if not _real_dir(root):
        return None
    obj = _read_object(root, cache_name(kind, key, day))
    if obj is None:
        return None
    return obj["reply"]


def _unlink_regular(root: Path, name: str) -> None:
    if _NAME.fullmatch(name) is None:
        return
    path = Path(root) / name
    try:
        info = path.lstat()
    except OSError:
        return
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return
    try:
        os.unlink(path)
    except OSError:
        return


def drop_previous_days(root: Path, day: str, *, keep: str) -> None:
    """Delete cache files from an earlier UTC day. Today's files and symlinks stay."""
    if not _real_dir(root):
        return
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if name == keep or not name.endswith(".json"):
            continue
        obj = _read_object(root, name)
        if obj is None:
            continue
        stored = obj.get("day")
        if isinstance(stored, str) and stored >= day:
            continue
        _unlink_regular(root, name)


def write_reply(root: Path, kind: str, key: str, day: str, reply: str) -> None:
    name = cache_name(kind, key, day)
    if _NAME.fullmatch(name) is None:
        raise OSError("cache name")
    payload: dict[str, object] = {"ok": True, "reply": reply, "kind": kind, "key": key, "day": day}
    data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    write_bytes(Path(root), name, data, create=True)
    drop_previous_days(Path(root), day, keep=name)
