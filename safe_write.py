"""Write one file without following a symlink.

Each parent is opened from the filesystem root with O_NOFOLLOW when that flag exists.
Bytes go to a temporary file in that directory, then os.replace.
The temporary name is not predictable. It is created with O_EXCL and mode 0600.
Replace waits until that inode has one link. An existing hard link is named when it is detached.
If the OS has no O_DIRECTORY or O_NOFOLLOW, the walk uses lstat and still refuses a symlink.
A path that cannot be checked is not written.
"""
from __future__ import annotations

import errno
import os
import secrets
import stat
from pathlib import Path

HARD_LINK_CUT = "Cut the hard link this file shared with another name"


def _opt(name: str) -> int:
    value = getattr(os, name, 0)
    return value if isinstance(value, int) and value > 0 else 0


def _use_unix_walk() -> bool:
    return _opt("O_DIRECTORY") != 0 and _opt("O_NOFOLLOW") != 0 and os.open in os.supports_dir_fd


def _dir_flags() -> int:
    return os.O_RDONLY | _opt("O_DIRECTORY") | _opt("O_NOFOLLOW") | _opt("O_CLOEXEC")


def _root_flags() -> int:
    return os.O_RDONLY | _opt("O_DIRECTORY") | _opt("O_CLOEXEC")


class WriteRefused(Exception):
    def __init__(self, kind: str, detail: str):
        self.kind = kind
        self.detail = detail
        super().__init__(f"{kind}: {detail}")


def _close_all(fds: list[int]) -> None:
    for fd in reversed(fds):
        try:
            os.close(fd)
        except OSError:
            pass


def _open_child(parent_fd: int, name: str) -> tuple[int | None, str]:
    # macOS returns ENOTDIR, not ELOOP, when O_NOFOLLOW opens a symlink.
    try:
        return os.open(name, _dir_flags(), dir_fd=parent_fd), ""
    except OSError as exc:
        if exc.errno == errno.ENOENT:
            return None, "missing"
        try:
            info = os.lstat(name, dir_fd=parent_fd)
        except OSError:
            return None, "error"
        if stat.S_ISLNK(info.st_mode):
            return None, "symlink"
        return None, "error"


def _ensure_dir(parent_fd: int, name: str) -> tuple[int | None, str]:
    fd, kind = _open_child(parent_fd, name)
    if kind != "missing":
        return fd, kind
    try:
        os.mkdir(name, dir_fd=parent_fd)
    except FileExistsError:
        pass
    except OSError:
        return None, "error"
    return _open_child(parent_fd, name)


def _abs_parts(path: Path) -> tuple[str, ...]:
    if not path.is_absolute():
        raise WriteRefused("outside", str(path) or ".")
    raw = path.as_posix()
    if "\x00" in raw or "\\" in raw:
        raise WriteRefused("outside", raw)
    parts = path.parts
    if not parts or parts[0] != "/":
        raise WriteRefused("outside", raw)
    body = parts[1:]
    if any(part in ("", ".", "..") or "/" in part or "\\" in part or "\x00" in part for part in body):
        raise WriteRefused("outside", raw)
    return body


def _file_parts(relative: str) -> tuple[str, ...]:
    if not relative or relative.startswith("/") or "\\" in relative or "\x00" in relative:
        raise WriteRefused("outside", relative or ".")
    parts = Path(relative).parts
    if not parts or any(part in ("", ".", "..") or "/" in part or "\\" in part or "\x00" in part for part in parts):
        raise WriteRefused("outside", relative)
    return parts


def directory_is_real(path: Path) -> None:
    """Refuse a symlink on path. A missing tail is allowed. Nothing is created."""
    parts = _abs_parts(path)
    opened: list[int] = []
    try:
        current = os.open("/", _root_flags())
        opened.append(current)
        for part in parts:
            fd, kind = _open_child(current, part)
            if kind == "symlink":
                raise WriteRefused("symlink", str(path))
            if kind == "missing":
                return
            if fd is None:
                raise WriteRefused("outside", str(path))
            opened.append(fd)
            current = fd
    finally:
        _close_all(opened)


def _open_dir(path: Path, *, create: bool) -> tuple[int, list[int]]:
    parts = _abs_parts(path)
    opened: list[int] = []
    current = os.open("/", _root_flags())
    opened.append(current)
    try:
        for part in parts:
            fd, kind = _ensure_dir(current, part) if create else _open_child(current, part)
            if kind == "symlink":
                raise WriteRefused("symlink", str(path))
            if fd is None:
                raise WriteRefused("missing" if kind == "missing" else "outside", str(path))
            opened.append(fd)
            current = fd
        return current, opened
    except Exception:
        _close_all(opened)
        raise


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        wrote = os.write(fd, view)
        if wrote <= 0:
            raise OSError("short write")
        view = view[wrote:]


def _single_name(parent_fd: int, tmp: str, fd: int, inode: int) -> bool:
    """True when the open file and the directory name are the same regular file, once."""
    try:
        held = os.fstat(fd)
        named = os.lstat(tmp, dir_fd=parent_fd)
    except OSError:
        return False
    return (
        stat.S_ISREG(held.st_mode)
        and stat.S_ISREG(named.st_mode)
        and held.st_ino == inode
        and named.st_ino == inode
        and held.st_nlink == 1
        and named.st_nlink == 1
    )


def _discard_temp(parent_fd: int, tmp: str, fd: int, inode: int) -> None:
    """Drop the bytes, then the name, only when that name still is this inode."""
    try:
        os.ftruncate(fd, 0)
    except OSError:
        pass
    try:
        named = os.lstat(tmp, dir_fd=parent_fd)
    except OSError:
        named = None
    if named is not None and named.st_ino == inode:
        try:
            os.unlink(tmp, dir_fd=parent_fd)
        except OSError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass


def _place_new(parent_fd: int, name: str, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _opt("O_NOFOLLOW") | _opt("O_CLOEXEC")
    fd = -1
    tmp = ""
    for _attempt in range(4):
        tmp = ".rewrite." + secrets.token_hex(16)
        try:
            fd = os.open(tmp, flags, 0o600, dir_fd=parent_fd)
            break
        except FileExistsError:
            fd = -1
    if fd < 0:
        raise OSError("temporary file exists")
    try:
        os.fchmod(fd, 0o600)
        held = os.fstat(fd)
        if not _single_name(parent_fd, tmp, fd, held.st_ino):
            _discard_temp(parent_fd, tmp, fd, held.st_ino)
            fd = -1
            raise WriteRefused("hardlink", name)
        _write_all(fd, data)
        if not _single_name(parent_fd, tmp, fd, held.st_ino):
            _discard_temp(parent_fd, tmp, fd, held.st_ino)
            fd = -1
            raise WriteRefused("hardlink", name)
        os.close(fd)
        fd = -1
        os.replace(tmp, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        placed = os.lstat(name, dir_fd=parent_fd)
        if placed.st_ino != held.st_ino or placed.st_nlink != 1:
            wipe = os.open(name, os.O_WRONLY | _opt("O_NOFOLLOW") | _opt("O_CLOEXEC"), dir_fd=parent_fd)
            _discard_temp(parent_fd, name, wipe, placed.st_ino)
            raise WriteRefused("hardlink", name)
    except WriteRefused:
        raise
    except Exception:
        if fd >= 0:
            try:
                inode = os.fstat(fd).st_ino
            except OSError:
                inode = -1
            _discard_temp(parent_fd, tmp, fd, inode)
            fd = -1
        else:
            try:
                os.unlink(tmp, dir_fd=parent_fd)
            except OSError:
                pass
        raise


def _same_regular(held: os.stat_result, named: os.stat_result) -> bool:
    return (
        stat.S_ISREG(held.st_mode)
        and stat.S_ISREG(named.st_mode)
        and not stat.S_ISLNK(named.st_mode)
        and held.st_ino == named.st_ino
        and held.st_dev == named.st_dev
        and held.st_nlink == 1
        and named.st_nlink == 1
    )


def _walk_real(path: Path, *, create: bool) -> None:
    """Refuse a symlink on any component. A missing tail is created only when asked."""
    parts = _abs_parts(path)
    current = Path("/")
    try:
        info = os.lstat(current)
    except OSError as exc:
        raise WriteRefused("outside", str(path)) from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise WriteRefused("outside", str(path))
    for part in parts:
        nxt = current / part
        try:
            info = os.lstat(nxt)
        except FileNotFoundError:
            if not create:
                raise WriteRefused("missing", str(path))
            try:
                os.mkdir(nxt)
            except FileExistsError:
                pass
            except OSError as exc:
                raise WriteRefused("outside", str(path)) from exc
            try:
                info = os.lstat(nxt)
            except OSError as exc:
                raise WriteRefused("outside", str(path)) from exc
        if stat.S_ISLNK(info.st_mode):
            raise WriteRefused("symlink", str(path))
        if not stat.S_ISDIR(info.st_mode):
            raise WriteRefused("outside", str(path))
        current = nxt


def _drop_checked_temp(tmp: Path | None, fd: int) -> None:
    if fd >= 0:
        try:
            os.ftruncate(fd, 0)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
    if tmp is None:
        return
    try:
        info = os.lstat(tmp)
    except OSError:
        return
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return
    try:
        os.unlink(tmp)
    except OSError:
        pass


def _write_checked(
    root: Path,
    relative: str,
    data: bytes,
    *,
    create: bool,
    exclusive: bool,
    cut_hardlink: bool,
) -> str:
    """Same refusal rules without O_NOFOLLOW or dir_fd. Uncheckable paths are not written."""
    file_parts = _file_parts(relative)
    directory = Path(root)
    if not directory.is_absolute():
        raise WriteRefused("outside", str(directory) or ".")
    try:
        root_info = os.lstat(directory)
    except OSError as exc:
        raise WriteRefused("outside", str(directory)) from exc
    if stat.S_ISLNK(root_info.st_mode):
        raise WriteRefused("symlink", str(directory))
    if not stat.S_ISDIR(root_info.st_mode):
        raise WriteRefused("outside", str(directory))
    if len(file_parts) > 1:
        directory = directory.joinpath(*file_parts[:-1])
    name = file_parts[-1]
    _walk_real(directory, create=create)
    final = directory / name
    note = ""
    try:
        info = os.lstat(final)
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise WriteRefused("outside", relative) from exc
    if info is not None and stat.S_ISLNK(info.st_mode):
        raise WriteRefused("symlink", relative)
    if info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink >= 2:
        if exclusive or not cut_hardlink:
            raise WriteRefused("hardlink", relative)
        note = HARD_LINK_CUT
    elif info is not None and (exclusive or not stat.S_ISREG(info.st_mode)):
        raise WriteRefused("exists", relative)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _opt("O_CLOEXEC")
    fd = -1
    tmp: Path | None = None
    try:
        for _attempt in range(4):
            tmp = directory / (".rewrite." + secrets.token_hex(16))
            try:
                fd = os.open(tmp, flags, 0o600)
                break
            except FileExistsError:
                fd = -1
                tmp = None
        if fd < 0 or tmp is None:
            raise OSError("temporary file exists")
        try:
            os.fchmod(fd, 0o600)
        except OSError as exc:
            raise WriteRefused("partial", relative) from exc
        held = os.fstat(fd)
        named = os.lstat(tmp)
        if not _same_regular(held, named):
            raise WriteRefused("hardlink", name)
        _write_all(fd, data)
        held = os.fstat(fd)
        named = os.lstat(tmp)
        if not _same_regular(held, named):
            raise WriteRefused("hardlink", name)
        os.close(fd)
        fd = -1
        os.replace(tmp, final)
        placed = os.lstat(final)
        if stat.S_ISLNK(placed.st_mode) or placed.st_ino != held.st_ino or placed.st_nlink != 1:
            if not stat.S_ISLNK(placed.st_mode) and placed.st_ino == held.st_ino:
                try:
                    os.unlink(final)
                except OSError:
                    pass
            raise WriteRefused("hardlink", name)
        return note
    except Exception:
        _drop_checked_temp(tmp, fd)
        raise


def write_bytes(
    root: Path,
    relative: str,
    data: bytes,
    *,
    create: bool = False,
    exclusive: bool = False,
    cut_hardlink: bool = True,
) -> str:
    """Write ``data`` to ``root/relative``. Return the hard-link note, or ``""``.

    ``create`` makes missing directories on the ``O_NOFOLLOW`` walk.
    ``exclusive`` refuses an existing final name.
    ``cut_hardlink`` False refuses a regular file with link count 2 or more.
    A symlink at the final name is refused before replace.
    """
    if not _use_unix_walk():
        try:
            return _write_checked(root, relative, data, create=create, exclusive=exclusive, cut_hardlink=cut_hardlink)
        except WriteRefused:
            raise
        except (AttributeError, NotImplementedError, OSError) as exc:
            raise WriteRefused("partial", relative) from exc
    file_parts = _file_parts(relative)
    directory = Path(root)
    if len(file_parts) > 1:
        directory = directory.joinpath(*file_parts[:-1])
    name = file_parts[-1]
    parent_fd, fds = _open_dir(directory, create=create)
    try:
        try:
            info = os.lstat(name, dir_fd=parent_fd)
        except FileNotFoundError:
            info = None
        note = ""
        if info is not None and stat.S_ISLNK(info.st_mode):
            raise WriteRefused("symlink", relative)
        if info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink >= 2:
            if exclusive or not cut_hardlink:
                raise WriteRefused("hardlink", relative)
            note = HARD_LINK_CUT
        elif info is not None and (exclusive or not stat.S_ISREG(info.st_mode)):
            raise WriteRefused("exists", relative)
        try:
            _place_new(parent_fd, name, data)
        except WriteRefused:
            raise
        except Exception as exc:
            raise WriteRefused("partial", relative) from exc
        return note
    finally:
        _close_all(fds)
