"""Choosing audio and subtitle tracks, and finding subtitle files. No Qt or mpv in here."""
import os

from lastframe import paths
from lastframe.library import titles
from lastframe.library.scan import VIDEO_TYPES

SUBTITLE_TYPES = (".srt", ".ass", ".ssa", ".vtt")
SUBTITLE_FOLDERS = {"subs", "sub", "subtitles"}


def _names(folder):
    try:
        return sorted(os.listdir(paths.extended(folder)), key=str.casefold)
    except OSError:
        return []


def subtitle_files(video):
    """Subtitle files that belong to this video: beside it, or in a Subs folder."""
    folder, file = os.path.split(paths.normal(video))
    stem = os.path.splitext(file)[0].casefold()
    names = _names(folder)
    alone = sum(n.lower().endswith(VIDEO_TYPES) for n in names) == 1

    def pick(where, everything):
        return [os.path.join(where, n) for n in _names(where)
                if n.lower().endswith(SUBTITLE_TYPES) and (everything or n.casefold().startswith(stem))]

    found = pick(folder, alone)
    for n in names:
        if n.casefold() in SUBTITLE_FOLDERS:
            subs = os.path.join(folder, n)
            found += pick(subs, alone)
            for inner in _names(subs):
                if inner.casefold() == stem:
                    found += pick(os.path.join(subs, inner), True)
    return found


def scope(video):
    """Episodes of a series share their track choice; a movie has its own."""
    parts = os.path.splitdrive(paths.normal(video))[1].strip("\\").split("\\")
    t = titles.parse("\\".join(parts[-4:]))
    return "tracks:" + ("series:" + titles.key(t.name) if t.kind == "episode" else os.path.normcase(parts[-1]))


def remember(track):
    """What to store about a chosen track, to find the same one in the next episode."""
    if track is None:
        return {"off": True}
    if track.get("external-filename"):
        return {"file": os.path.basename(track["external-filename"])}
    return {"lang": track.get("lang"), "title": track.get("title"), "id": track["id"]}


def find(tracks, choice):
    """The track that fits a stored choice best, or None."""
    if "file" in choice:
        return next((t for t in tracks if os.path.basename(t.get("external-filename") or "") == choice["file"]), None)
    inside = [t for t in tracks if not t.get("external-filename")]
    same = [t for t in inside if t.get("lang") == choice.get("lang")]
    if not same or (choice.get("lang") is None and len(inside) < 2):
        return None
    return max(same, key=lambda t: (t.get("title") == choice.get("title"), t["id"] == choice.get("id")))
