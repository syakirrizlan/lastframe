"""Writing watch-progress.txt and watch-list.txt so they match the VLC tracker's own output.

The list follows Update-List and Get-Title in movie-tracker.ps1. Keep them the same.
"""
import codecs
import os
import re
import time

from lastframe import paths
from lastframe.textfiles.progress import FILE_NAME, LINE

LIST_NAME = "watch-list.txt"
HEADER = "MOVIE TRACKER - most recent first. This file is rewritten automatically, so edits here are lost."
BOM = codecs.BOM_UTF8
ATTEMPTS = 15
PAUSE = 0.1


def _clock(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}"


def status(position, duration, finished):
    if finished:
        return "Finished"
    if duration:
        return f"Stopped at {_clock(position)} of {_clock(duration)} ({int(100 * position / duration)}%)"
    return f"Stopped at {_clock(position)}"


def session_line(when, what, path):
    """`when` is an ISO time."""
    return f"{when[:10]} {when[11:16]} | {what} | {os.path.basename(path)}"


def _read(file):
    try:
        with open(file, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _replace(file, make):
    """Safely rewrite a file as make(current bytes). None from make means leave it alone.

    The new text goes to a temporary file first, so a crash cannot leave a half-written one.
    The other program does not lock these files, so look again just before replacing.
    """
    file = paths.extended(file)
    part = file + ".lastframe-tmp"
    for attempt in range(ATTEMPTS):
        try:
            before = _read(file)
            data = make(before)
            if data is None or data == before:
                return
            with open(part, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if _read(file) == before:
                os.replace(part, file)
                return
        except PermissionError:
            if attempt == ATTEMPTS - 1:
                raise
        finally:
            try:
                os.remove(part)
            except OSError:
                pass
        time.sleep(PAUSE)
    raise PermissionError(f"{file} kept changing")


def has_line(folder, line):
    data = _read(paths.extended(os.path.join(folder, FILE_NAME))) or b""
    return line.encode() in data.removeprefix(BOM).splitlines()


def add_line(folder, line):
    """Add a session line, newest first. Existing lines stay byte for byte. Adding twice is harmless."""
    new = line.encode()

    def make(before):
        lines = (before or b"").removeprefix(BOM).splitlines(keepends=True)
        if new in [l.rstrip(b"\r\n") for l in lines]:
            return None
        # Normally the top; lower when a line is late, such as after a crash
        at = 0
        for i, old in enumerate(lines):
            m = LINE.match(old.decode("utf-8", "replace").rstrip("\r\n"))
            if m and m[1] > line[:16]:
                at = i + 1
        if at and not lines[at - 1].endswith(b"\n"):
            lines[at - 1] += b"\r\n"
        lines.insert(at, new + b"\r\n")
        return BOM + b"".join(lines)
    _replace(os.path.join(folder, FILE_NAME), make)


# watch-list.txt

def list_title(name):
    base = name[:name.rfind(".")] if "." in name else name
    m = re.match(r"(.+?S\d\dE\d\d)", base, re.I)
    if m:
        return re.sub(r"[._]+", " ", m[1])
    m = re.match(r"(.+)[. (]((?:19|20)\d\d)(?!\d)", base)
    if m:
        return re.sub(r"[._(]+", " ", m[1]).strip() + f" ({m[2]})"
    return base


def _width(text):
    return len(text.encode("utf-16-le")) // 2    # .NET counts UTF-16 units


def _pad(text, width):
    return text + " " * (width - _width(text))


def list_text(files):
    """`files` is [(folder, modified time, text)]. None when there are no entries."""
    entries = []
    for folder, saved, text in files:
        for n, line in enumerate(re.split(r"\r\n|\r|\n", text)):
            m = LINE.match(line)
            if m:
                entries.append((m[1], saved, n, m[2], m[3], folder))
    entries.sort(key=lambda e: e[2])
    entries.sort(key=lambda e: (e[0], e[1]), reverse=True)
    seen, rows = set(), []
    for when, _, _, what, name, folder in entries:
        video = os.path.join(folder, name)
        if video.upper() in seen:
            continue
        # Moved, with a newer entry in its new folder. The plain path is on purpose:
        # like the tracker, this does not see paths over 260 characters.
        if name.upper() in seen and not os.path.isfile(video):
            continue
        seen |= {video.upper(), name.upper()}
        rows.append((when, what, list_title(name), folder))
    if not rows:
        return None
    w1, w2 = max(_width(r[1]) for r in rows), max(_width(r[2]) for r in rows)
    lines = [HEADER, ""] + [f"{a} | {_pad(b, w1)} | {_pad(c, w2)} | {d}" for a, b, c, d in rows]
    return "\r\n".join(lines) + "\r\n"


def rebuild_list(root):
    """Rebuild the list where it already is, or in the root when there is none yet."""
    root = paths.normal(root)
    files, target = [], None
    for folder, _, names in os.walk(paths.extended(root)):
        for name in names:
            if name.lower() == FILE_NAME:
                file = os.path.join(folder, name)
                with open(file, encoding="utf-8-sig", errors="replace", newline="") as f:
                    files.append((paths.normal(folder), os.stat(file).st_mtime_ns, f.read()))
            elif name.lower() == LIST_NAME:
                target = target or paths.normal(os.path.join(folder, name))
    text = list_text(files)
    if text is not None:
        _replace(target or os.path.join(root, LIST_NAME), lambda _: BOM + text.encode())
