"""Reading watch-progress.txt, which the VLC tracker writes too."""
import re
from dataclasses import dataclass
from datetime import datetime

FILE_NAME = "watch-progress.txt"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d) \| (.+?) \| (.+)$", re.ASCII)
TIME = re.compile(r"(\d+):(\d\d):(\d\d)", re.ASCII)


@dataclass(frozen=True)
class Entry:
    when: str                     # ISO, to the minute
    name: str
    position: float | None
    duration: float | None
    finished: bool
    estimated: bool


def _seconds(match):
    h, m, s = map(int, match.groups())
    return float(h * 3600 + m * 60 + s)


def parse_line(line):
    m = LINE.match(line.strip("\r\n"))
    if not m:
        return None
    try:
        when = datetime.strptime(m[1], "%Y-%m-%d %H:%M").isoformat(timespec="seconds")
    except ValueError:
        return None
    what = m[2]
    times = [_seconds(t) for t in TIME.finditer(what)]
    exact = what.startswith("Stopped at") and bool(times)
    return Entry(when, m[3], times[0] if times else None, times[1] if exact and len(times) > 1 else None,
                 what.startswith("Finished"), not exact and what != "Finished")


def parse(text):
    """Entries in file order: newest first."""
    return [e for e in map(parse_line, text.lstrip("\ufeff").splitlines()) if e]
