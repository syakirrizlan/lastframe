"""Reading VLC's saved positions. Read only: VLC's file is never written."""
import os
import re
from urllib.parse import unquote

INI = os.path.join(os.environ.get("APPDATA", ""), "vlc", "vlc-qt-interface.ini")
ITEM = re.compile(r'"((?:[^"\\]|\\.)*)"|([^,\s][^,]*)')


def _values(section, name):
    m = re.search(rf"^{name}=(.*?)\r?$", section, re.M)
    if not m:
        return []
    return [re.sub(r"\\(.)", r"\1", i[1]) if i[1] is not None else (i[2] or "").strip()
            for i in ITEM.finditer(m[1])]


def parse(text):
    """[(path, seconds or None)], most recent first."""
    m = re.search(r"\[RecentsMRL\]\r?\n(.*?)(?=\r?\n\[|\Z)", text, re.S)
    if not m:
        return []
    urls, times = _values(m[1], "list"), _values(m[1], "times")
    if len(urls) != len(times):
        return []
    found = []
    for url, ms in zip(urls, times):
        if url.startswith("file:///") and re.fullmatch(r"-?\d+", ms):
            path = os.path.normpath(unquote(url[8:]))
            found.append((path, int(ms) / 1000 if int(ms) > 0 else None))
    return found


def read(file=INI):
    """(entries, modified time), or ([], None) when VLC has no file."""
    try:
        with open(file, encoding="utf-8", errors="replace", newline="") as f:
            return parse(f.read()), os.path.getmtime(file)
    except OSError:
        return [], None
