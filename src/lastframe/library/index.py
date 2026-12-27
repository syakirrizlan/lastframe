"""Keeping the database in step with the folder, and grouping videos for the screen."""
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from lastframe import paths
from lastframe.library import titles


def _watched(path, root):
    return any(titles.is_watched_folder(p) for p in os.path.relpath(path, root).split(os.sep)[:-1])


def sync(db, result):
    """Record new, moved and deleted files. A move keeps its history; a copy shares it."""
    rows = {r["path_key"]: r for r in db.videos()}
    found = {os.path.normcase(f.path): f for f in result.files}
    gone = {}
    for k, r in rows.items():
        if k not in found:
            gone.setdefault((r["name_key"], r["size"]), []).append(r)
    with db.transaction():
        for k, r in rows.items():
            f = found.get(k)
            if f is None:
                if r["present"]:
                    db.update(r["id"], present=0)
            elif not r["present"] or (r["size"], r["mtime"], r["path"]) != (f.size, f.mtime, f.path):
                same_content = (r["size"], r["mtime"]) == (f.size, f.mtime)
                db.update(r["id"], present=1, size=f.size, mtime=f.mtime, path=f.path,
                          incomplete=r["incomplete"] if same_content else None)
        for k, f in found.items():
            if k in rows:
                continue
            same = gone.get((os.path.normcase(os.path.basename(f.path)), f.size), [])
            # A move only if the old file is really gone, not just outside this folder
            moved = [r for r in same if not os.path.exists(paths.extended(r["path"]))]
            if moved:
                r = max(moved, key=lambda r: r["updated_at"] or "")
                same.remove(r)
                db.update(r["id"], path=f.path, path_key=k, present=1, mtime=f.mtime)
                video = r["id"]
            else:
                video = db.add(f.path, f.size, f.mtime)
            if _watched(f.path, result.root):
                db.mark_finished(video)


def import_vlc(db, entries, modified):
    """First run only. Never replaces a time Lastframe already has."""
    rows = [r for r in db.videos() if r["present"]]
    by_path = {r["path_key"]: r for r in rows}
    by_name = {}
    for r in rows:
        by_name.setdefault(r["name_key"], []).append(r)
    taken = {r["id"] for r in rows if r["position"] is not None}
    count = 0

    def use(row, seconds, order):
        nonlocal count
        if row["id"] in taken:
            return
        # VLC keeps no dates, only the order, so count back from its file's own time
        when = datetime.fromtimestamp(modified) - timedelta(seconds=order)
        db.set_position(row["id"], seconds, None, when.isoformat(timespec="seconds"), estimated=False)
        twins = [r["id"] for r in by_name[row["name_key"]] if r["size"] == row["size"]]
        taken.update(twins)
        count += 1

    with db.transaction():
        left = []
        for order, (path, seconds) in enumerate(entries):
            if seconds is None:
                continue
            row = by_path.get(os.path.normcase(path))
            use(row, seconds, order) if row else left.append((path, seconds, order))
        for path, seconds, order in left:    # moved since VLC played it
            same = by_name.get(os.path.normcase(os.path.basename(path)), [])
            if len({r["size"] for r in same}) == 1 and not os.path.exists(paths.extended(path)):
                use(same[0], seconds, order)
    return count


def apply_progress(db, progress, playing=None):
    """Take over newer lines from watch-progress.txt. An estimate never replaces an exact time."""
    rows = {r["path_key"]: r for r in db.videos()}
    with db.transaction():
        for folder, entries in progress:
            by_name = {}
            for e in entries:
                by_name.setdefault(os.path.normcase(e.name), []).append(e)
            for name, lines in by_name.items():
                r = rows.get(os.path.normcase(os.path.join(folder, name)))
                if r is None or (playing and paths.same(r["path"], playing)):
                    continue
                last = (r["updated_at"] or "")[:16]
                new = [e for e in lines if e.when[:16] > last]
                exact = next((e for e in new if e.position is not None and not e.estimated), None)
                guess = next((e for e in new if e.position is not None and e.estimated), None)
                if exact:
                    db.set_position(r["id"], exact.position, exact.duration, exact.when, estimated=False)
                elif guess and (r["position"] is None or r["estimated"]):
                    db.set_position(r["id"], guess.position, None, guess.when, estimated=True)
                if new and new[0].finished:
                    db.mark_finished(r["id"], new[0].when)


@dataclass
class Item:
    """One video on screen. Identical copies are one item."""
    title: titles.Title
    copies: list

    @property
    def row(self):
        """The copy to play: a complete one if there is one."""
        return min(self.copies, key=lambda r: bool(r["incomplete"]))

    @property
    def percent(self):
        r = self.row
        return min(99, int(100 * r["position"] / r["duration"])) if r["position"] and r["duration"] else None

    @property
    def state(self):
        r = self.row
        if r["incomplete"]:
            return "Incomplete download"
        if r["finished"]:
            return "Finished"
        if not r["position"]:
            return "Not started"
        return f"{self.percent}%" if self.percent else "Started"

    @property
    def started(self):
        return bool(self.row["position"]) and not self.row["finished"]

    @property
    def search_text(self):
        t = self.title
        return " ".join((t.label, t.code, t.episode_title, t.parent, os.path.basename(self.row["path"]))).casefold()


@dataclass
class Series:
    name: str
    episodes: list = field(default_factory=list)

    @property
    def watched(self):
        return sum(bool(e.row["finished"]) for e in self.episodes)

    @property
    def next(self):
        started = [e for e in self.episodes if e.started]
        if started:
            return max(started, key=lambda e: e.row["updated_at"] or "")
        last = max((i for i, e in enumerate(self.episodes) if e.row["finished"]), default=-1)
        after = self.episodes[last + 1:] or [e for e in self.episodes if not e.row["finished"]]
        return after[0] if after else None


@dataclass
class Library:
    movies: list
    series: list
    extras: list
    continuing: list


def _sort(text):
    return re.sub(r"^(the|a|an) ", "", text.casefold())


def build(rows, root):
    groups = {}
    for r in rows:
        if r["present"]:
            groups.setdefault((r["name_key"], r["size"]), []).append(r)
    movies, extras, series = [], [], {}
    for copies in groups.values():
        copies.sort(key=lambda r: r["path_key"])
        item = Item(titles.parse(os.path.relpath(copies[0]["path"], root)), copies)
        if item.title.kind == "episode":
            series.setdefault(titles.key(item.title.name), Series(item.title.name)).episodes.append(item)
        else:
            (extras if item.title.kind == "extra" else movies).append(item)
    for s in series.values():
        s.episodes.sort(key=lambda e: (e.title.season, e.title.episode, e.row["path_key"]))
    everything = movies + [e for s in series.values() for e in s.episodes]
    return Library(
        sorted(movies, key=lambda m: (_sort(m.title.name), m.title.year or 0)),
        sorted(series.values(), key=lambda s: _sort(s.name)),
        sorted(extras, key=lambda x: (_sort(x.title.parent), _sort(x.title.name))),
        sorted((i for i in everything if i.started), key=lambda i: i.row["updated_at"] or "", reverse=True),
    )
