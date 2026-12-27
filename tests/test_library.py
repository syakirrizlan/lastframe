import os
import shutil

import pytest

from lastframe import vlc_import
from lastframe.db import Database
from lastframe.library import index
from lastframe.library.scan import looks_incomplete, scan
from lastframe.textfiles import progress


@pytest.fixture
def lib(tmp_path):
    return Lib(tmp_path)


class Lib:
    def __init__(self, tmp):
        self.root = tmp / "Movies [x] ~ it's"
        self.root.mkdir()
        self.db = Database(str(tmp / "t.db"))

    def add(self, path, size=100):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * size)
        return str(p)

    def sync(self):
        index.sync(self.db, scan(str(self.root)))
        return index.build(self.db.videos(), str(self.root))

    def set(self, path, position, duration=1000.0, when="2024-01-01T10:00:00"):
        self.db.set_position(self.db.video(path)["id"], position, duration, when)

    def progress(self, folder, text, playing=None):
        index.apply_progress(self.db, [(str(self.root / folder), progress.parse(text))], playing)


def test_moving_to_watched_keeps_history(lib):
    old = lib.add("Show S01\\Show - S01E01.mkv")
    lib.sync()
    lib.set(old, 500)
    before = lib.db.video(old)["id"]
    new = lib.root / "Show S01" / "watched" / "Show - S01E01.mkv"
    new.parent.mkdir()
    shutil.move(old, new)
    view = lib.sync()
    [episode] = view.series[0].episodes
    assert episode.row["id"] == before and episode.row["position"] == 500 and episode.row["finished"]
    assert view.continuing == []


def test_a_copy_is_not_a_move_and_shares_the_position(lib):
    a = lib.add("Film.2021.mp4")
    lib.sync()
    lib.set(a, 300)
    b = lib.add("Film\\Film.2021.mp4")
    view = lib.sync()
    [movie] = view.movies
    assert len(movie.copies) == 2 and movie.percent == 30
    lib.set(b, 600)
    assert lib.db.video(a)["position"] == 600
    os.remove(a)
    assert len(lib.sync().movies[0].copies) == 1


def test_same_name_but_other_size_is_another_video(lib):
    a = lib.add("A\\Film.2021.mp4", 100)
    lib.add("B\\Film.2021.mp4", 200)
    lib.sync()
    lib.set(a, 300)
    assert sorted(m.state for m in lib.sync().movies) == ["30%", "Not started"]


def test_the_complete_copy_is_played(lib):
    a, b = lib.add("Film.2021.mp4"), lib.add("Film\\Film.2021.mp4")
    lib.sync()
    lib.db.update(lib.db.video(a)["id"], incomplete=1)
    [movie] = lib.sync().movies
    assert movie.row["path"] == b and movie.state == "Not started"


def test_deleted_file_comes_back_with_its_time(lib):
    a = lib.add("Film.2021.mp4")
    lib.sync()
    lib.set(a, 300)
    os.remove(a)
    assert lib.sync().movies == []
    lib.add("Film.2021.mp4")
    assert lib.sync().movies[0].percent == 30


def test_unplugged_drive_changes_nothing(lib):
    assert scan(str(lib.root / "missing")) is None


def test_file_outside_the_folder_is_a_copy_while_it_exists(lib, tmp_path):
    outside = tmp_path / "Film.2021.mp4"
    outside.write_bytes(b"x" * 100)
    lib.set(str(outside), 300)
    lib.add("Film.2021.mp4")
    assert lib.sync().movies[0].percent == 30
    assert lib.db.video(str(outside))["path"] == str(outside)


def test_finished_is_a_label_and_keeps_the_time(lib):
    a = lib.add("Film.2021.mp4")
    lib.sync()
    lib.set(a, 929)
    assert not lib.db.video(a)["finished"]
    lib.set(a, 931)
    row = lib.db.video(a)
    assert row["finished"] and row["position"] == 931
    lib.set(a, 5)
    assert lib.db.video(a)["finished"]
    lib.set(a, 400)
    assert not lib.db.video(a)["finished"]


def test_next_episode(lib):
    for n in range(1, 5):
        lib.add(f"Show S01\\{'watched' if n < 3 else '.'}\\Show - S01E0{n}.mkv")
    s = lib.sync().series[0]
    assert (s.watched, s.next.title.code) == (2, "S01E03")
    lib.set(s.episodes[3].row["path"], 400)
    assert lib.sync().series[0].next.title.code == "S01E04"


# watch-progress.txt

LINES = {
    "2024-05-01 23:05 | Stopped at 0:07:21 of 1:57:49 (6%) | F.mp4": (441, 7069, False, False),
    "2024-05-01 23:05 | Stopped at 0:09:33 | F.mp4": (573, None, False, False),
    "2024-05-01 23:05 | Finished | F.mp4": (None, None, True, False),
    "2024-05-01 23:05 | Finished (estimated) | F.mp4": (None, None, True, True),
    "2024-05-01 23:05 | Just started, about 0:00:07 (estimated) | F.mp4": (7, None, False, True),
    "2024-05-01 23:05 | Near the start or end (before that: 1:00:00) | F.mp4": (3600, None, False, True),
    "2024-05-01 23:05 | Near the start or end (VLC saved no time) | F.mp4": (None, None, False, True),
}


@pytest.mark.parametrize("line, want", LINES.items())
def test_progress_lines(line, want):
    [e] = progress.parse("\ufeff" + line + "\r\nnot a line\r\n")
    assert (e.position, e.duration, e.finished, e.estimated) == want


def test_an_estimate_never_replaces_an_exact_time(lib):
    a = lib.add("F.mp4")
    lib.sync()
    lib.progress(".", "2024-05-02 10:00 | Just started, about 0:00:07 (estimated) | F.mp4\r\n"
                      "2024-05-01 10:00 | Stopped at 0:10:00 of 1:00:00 (16%) | F.mp4")
    assert (lib.db.video(a)["position"], lib.db.video(a)["estimated"]) == (600, 0)
    lib.progress(".", "2024-05-03 10:00 | Just started, about 0:00:09 (estimated) | F.mp4")
    assert lib.db.video(a)["position"] == 600


def test_newer_vlc_line_wins_and_older_does_not(lib):
    a = lib.add("F.mp4")
    lib.sync()
    lib.set(a, 100.5, when="2024-05-01T10:00:30")
    lib.progress(".", "2024-05-01 10:00 | Stopped at 0:09:00 of 1:00:00 (15%) | F.mp4")
    assert lib.db.video(a)["position"] == 100.5
    lib.progress(".", "2024-05-01 10:01 | Stopped at 0:09:00 of 1:00:00 (15%) | F.mp4", playing=a)
    assert lib.db.video(a)["position"] == 100.5
    lib.progress(".", "2024-05-01 10:01 | Stopped at 0:09:00 of 1:00:00 (15%) | F.mp4")
    assert lib.db.video(a)["position"] == 540


# VLC

INI = ("[Other]\r\nlist=file:///X:/no.mp4\r\n[RecentsMRL]\r\n"
       'list=file:///D:/M/A%20%5B1%5D.mp4, "file:///D:/M/Bread, Butter.mkv", http://x/y.mp4, file:///D:/M/%E2%80%9Cq%E2%80%9D.mkv\r\n'
       "times=444760, 0, 5000, -1\r\n\r\n[Next]\r\nlist=z\r\n")


def test_vlc_file():
    assert vlc_import.parse(INI) == [("D:\\M\\A [1].mp4", 444.76), ("D:\\M\\Bread, Butter.mkv", None), ("D:\\M\\“q”.mkv", None)]
    assert vlc_import.parse("") == [] and vlc_import.parse("[RecentsMRL]\nlist=file:///a, file:///b\ntimes=1\n") == []


def test_vlc_import(lib):
    exact = lib.add("Film.2021.mp4")
    moved = lib.add("Show S01\\watched\\Show - S01E01.mkv")
    known = lib.add("Known.2020.mp4")
    lib.sync()
    lib.set(known, 50)
    old = str(lib.root / "Show S01" / "Show - S01E01.mkv")
    n = index.import_vlc(lib.db, [(exact, 111.0), (old, 940.0), (known, 999.0)], 1_700_000_000)
    assert n == 2
    assert lib.db.video(exact)["position"] == 111.0
    assert lib.db.video(moved)["position"] == 940.0 and lib.db.video(moved)["finished"]
    assert lib.db.video(known)["position"] == 50


def test_vlc_name_that_fits_two_videos_is_skipped(lib):
    lib.add("A\\E01.mkv", 100)
    lib.add("B\\E01.mkv", 200)
    lib.sync()
    assert index.import_vlc(lib.db, [(str(lib.root / "Old" / "E01.mkv"), 5.0)], 1_700_000_000) == 0


def test_empty_files_are_spotted(tmp_path):
    good, bad = tmp_path / "g", tmp_path / "b"
    good.write_bytes(b"\1" * 200_000)
    bad.write_bytes(b"\1" * 30_000 + b"\0" * 170_000)
    assert not looks_incomplete(str(good), 200_000) and looks_incomplete(str(bad), 200_000)


def test_stage_1_database_is_upgraded(tmp_path):
    import sqlite3
    from lastframe import db as module
    file = str(tmp_path / "old.db")
    con = sqlite3.connect(file)
    con.executescript(module.SCHEMA)
    con.execute("INSERT INTO videos (path_key, path, size, duration, position) VALUES ('c:\\a.mkv', 'C:\\A.mkv', 5, 100, 97)")
    con.commit()
    con.close()
    [row] = Database(file).videos()
    assert (row["name_key"], row["position"], row["finished"]) == ("a.mkv", 97, 1)
