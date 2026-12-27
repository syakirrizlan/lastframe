import os
import subprocess
import threading
import time

import pytest

from lastframe.textfiles import progress, writer

# The tracker is personal, so it is not in the repo. Without it these comparisons are skipped.
TRACKER = os.path.join(os.path.dirname(__file__), "..", "private", "movie-tracker.ps1")
needs_tracker = pytest.mark.skipif(not os.path.exists(TRACKER), reason="no private/movie-tracker.ps1")
BOM = b"\xef\xbb\xbf"


def run_tracker(root, target, tmp, ini="none.ini", *more):
    r = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", TRACKER, "-Once", "-Root", str(root),
         "-ListPath", str(target), "-IniPath", str(tmp / ini), "-StatePath", str(tmp / "state.json"), *more],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and not r.stderr, r.stderr


def test_line_format(tmp_path):
    what = writer.status(441.9, 7069.9, False)
    line = writer.session_line("2024-05-01T23:05:59", what, "D:\\M\\Spider.Web.2024-[GRP].mp4")
    assert line == "2024-05-01 23:05 | Stopped at 0:07:21 of 1:57:49 (6%) | Spider.Web.2024-[GRP].mp4"
    assert writer.status(10, 7000, False) == "Stopped at 0:00:10 of 1:56:40 (0%)"
    assert writer.status(573, None, False) == "Stopped at 0:09:33"
    assert writer.status(6990, 7000, True) == "Finished"
    [e] = progress.parse(line)
    assert (e.position, e.duration, e.estimated) == (441, 7069, False)


def test_new_file(tmp_path):
    writer.add_line(str(tmp_path), "2024-05-01 10:00 | Finished | “A”.mp4")
    assert (tmp_path / "watch-progress.txt").read_bytes() == BOM + "2024-05-01 10:00 | Finished | “A”.mp4\r\n".encode()
    assert os.listdir(tmp_path) == ["watch-progress.txt"]


def test_existing_lines_are_kept_byte_for_byte(tmp_path):
    f = tmp_path / "watch-progress.txt"
    old = b"2024-05-02 09:00 | Finished | b.mp4\r\nmy own note \xff\xfe\n2024-05-01 09:00 | Finished | a.mp4"
    f.write_bytes(BOM + old)
    writer.add_line(str(tmp_path), "2024-05-03 09:00 | Finished | c.mp4")
    assert f.read_bytes() == BOM + b"2024-05-03 09:00 | Finished | c.mp4\r\n" + old


def test_late_line_goes_in_date_order_and_only_once(tmp_path):
    for line in ("2024-05-01 09:00 | Finished | a.mp4", "2024-05-03 09:00 | Finished | c.mp4",
                 "2024-05-02 09:00 | Finished | b.mp4", "2024-05-02 09:00 | Finished | b.mp4"):
        writer.add_line(str(tmp_path), line)
    assert [e.name for e in progress.parse((tmp_path / "watch-progress.txt").read_text("utf-8"))] == ["c.mp4", "b.mp4", "a.mp4"]
    assert writer.has_line(str(tmp_path), "2024-05-02 09:00 | Finished | b.mp4")
    assert not writer.has_line(str(tmp_path), "2024-05-02 09:00 | Finished | z.mp4")


def test_waits_for_a_locked_file(tmp_path):
    f = tmp_path / "watch-progress.txt"
    f.write_bytes(BOM + b"2024-05-01 09:00 | Finished | a.mp4\r\n")
    held = open(f, "rb")    # Windows refuses to replace an open file
    threading.Timer(0.5, held.close).start()
    writer.add_line(str(tmp_path), "2024-05-02 09:00 | Finished | b.mp4")
    assert f.read_bytes().count(b"\r\n") == 2


def test_gives_up_cleanly_when_locked_for_long(tmp_path, monkeypatch):
    monkeypatch.setattr(writer, "PAUSE", 0.01)
    f = tmp_path / "watch-progress.txt"
    f.write_bytes(BOM + b"old\r\n")
    with open(f, "rb"), pytest.raises(PermissionError):
        writer.add_line(str(tmp_path), "2024-05-02 09:00 | Finished | b.mp4")
    assert f.read_bytes() == BOM + b"old\r\n" and os.listdir(tmp_path) == ["watch-progress.txt"]


def test_line_added_by_the_other_program_meanwhile_is_kept(tmp_path, monkeypatch):
    f = tmp_path / "watch-progress.txt"
    f.write_bytes(BOM + b"2024-05-01 09:00 | Finished | a.mp4\r\n")
    real, calls = writer._read, []

    def read(file):
        data = real(file)
        calls.append(1)
        if len(calls) == 1:
            f.write_bytes(BOM + b"2024-05-02 09:00 | Finished | vlc.mp4\r\n" + data.removeprefix(BOM))
        return data
    monkeypatch.setattr(writer, "_read", read)
    writer.add_line(str(tmp_path), "2024-05-03 09:00 | Finished | mine.mp4")
    assert [e.name for e in progress.parse(f.read_text("utf-8"))] == ["mine.mp4", "vlc.mp4", "a.mp4"]


NAMES = ["Spider.Web.2024.1080p.WEBRip-[GRP].mp4", "Iron.Show.S01E01.The.Door.1080p.mkv", "Iron Show S02e01 The Lamp.mkv",
         "S01E04-The Mirror [1A2B3C4D].mkv", "[GRP] Umi - Umi no Uta - 17.mkv", "Runner 2049 (2017) 1080p.mkv",
         "Travellers 2016 REPACK 1080p BluRay x265.mkv", "Iron Show (2021) - S01E01 - It's Raining (1080p).mkv",
         "The Cast of “Glass”.mkv", "plain", "movie.2160p.20199.mkv", "🎬 Film.2020.mp4", "ÉTÉ.1999.mkv", "a_b._c.2001.x.mkv"]


@needs_tracker
def test_list_is_identical_to_the_trackers(tmp_path):
    root = tmp_path / "It's [my] ~ library"
    statuses = ["Finished", "Finished (estimated)", "Stopped at 0:07:21 of 1:57:49 (6%)", "Stopped at 0:09:33",
                "Just started, about 0:00:07 (estimated)", "Near the start or end (VLC saved no time)"]
    for i, name in enumerate(NAMES):
        folder = root / f"F{i:02} (x)  [y]"
        folder.mkdir(parents=True)
        if i % 3:
            (folder / name).write_bytes(b"x")
        for k in range(3):
            writer.add_line(str(folder), f"2024-05-{1 + (i * 7 + k * 5) % 28:02} 1{i % 10}:0{k} | {statuses[(i + k) % 6]} | {name}")
    # A moved episode, a copy, two videos in one folder, equal minutes, and junk lines
    for where, exists in (("Show", False), ("Show\\watched", True), ("Copy1", True), ("Copy2", True)):
        folder = root / where
        folder.mkdir(parents=True, exist_ok=True)
        name = "Move.S01E01.mkv" if "Show" in where else "Copy.2020.mp4"
        if exists:
            (folder / name).write_bytes(b"x")
        writer.add_line(str(folder), f"2024-06-01 10:00 | Finished | {name}")
        writer.add_line(str(folder), f"2024-06-0{2 if 'watched' in where else 1} 10:00 | Stopped at 0:01:00 | {name.upper()}")
        writer.add_line(str(folder), "2024-06-01 10:00 | Finished | other.mkv")
        with open(folder / "watch-progress.txt", "ab") as f:
            f.write(b"junk\r\n2024-1-1 10:00 | x | y\r\n")
        time.sleep(0.02)
    theirs = tmp_path / "theirs.txt"
    run_tracker(root, theirs, tmp_path)
    writer.rebuild_list(str(root))
    mine = (root / "watch-list.txt").read_bytes()
    assert mine.decode("utf-8-sig").splitlines() == theirs.read_text("utf-8-sig").splitlines()
    assert mine == theirs.read_bytes()


def test_no_entries_leaves_the_list_alone(tmp_path):
    (tmp_path / "watch-list.txt").write_bytes(b"old")
    writer.rebuild_list(str(tmp_path))
    assert (tmp_path / "watch-list.txt").read_bytes() == b"old"
