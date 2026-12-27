"""Whole-app tests of the tracker files, in a temporary library."""
import os
import subprocess
import sys
import time

import pytest

from lastframe.db import Database
from lastframe.textfiles import progress, writer
from lastframe.ui.settings import SettingsDialog
from test_library_screen import app, click, clip, until, wait  # noqa: F401  (fixtures)
from test_writer import needs_tracker, run_tracker

NAME = "Harbour.Lights.2024.1080p.mkv"


def lines(root):
    f = root / "watch-progress.txt"
    return progress.parse(f.read_text("utf-8")) if f.exists() else []


def watch(w, title, seconds):
    click(w, title)
    assert until(lambda: w.recorder.ready)
    w.seek(seconds)
    wait(600)
    w.back()    # not the Esc key: windows of parallel test runs take focus from each other


def test_nothing_is_written_until_it_is_switched_on(app):
    watch(app, "Harbour Lights", 60)
    wait(300)
    assert not [f for _, _, names in os.walk(app.root) for f in names if f.endswith((".txt", "-tmp"))]
    dialog = SettingsDialog(app.service, lambda: None, app)
    dialog.confirm = lambda _: False
    dialog.text_files.click()
    assert not app.service.text_files and not dialog.text_files.isChecked()
    dialog.confirm = lambda _: True
    dialog.text_files.click()
    assert app.service.text_files and dialog.text_files.isChecked()
    assert lines(app.root) == []    # earlier viewing is not added afterwards


def test_one_line_per_session_and_none_for_autosaves(app):
    app.service.set_text_files(True)
    watch(app, "Harbour Lights", 60)
    for _ in range(3):
        app.save()
    [first] = lines(app.root)
    assert first.name == NAME and abs(first.position - 60) <= 2 and first.duration in (119, 120)
    watch(app, "Harbour Lights", 116)
    assert [e.finished for e in lines(app.root)] == [True, False]
    text = (app.root / "watch-list.txt").read_text("utf-8-sig")
    assert text.count("Harbour Lights (2024)") == 1 and "| Finished |" in text
    # Reading our own line back must not blur the exact position
    before = app.db.video(str(app.root / NAME))["position"]
    app.service.rescan()
    wait(800)
    assert app.db.video(str(app.root / NAME))["position"] == before


def test_a_line_lost_to_the_other_program_is_restored(app):
    app.service.set_text_files(True)
    watch(app, "Harbour Lights", 60)
    f = app.root / "watch-progress.txt"
    f.write_bytes(writer.BOM + b"2024-01-01 10:00 | Finished | other.mkv\r\n")
    assert until(lambda: len(lines(app.root)) == 2, 8), app.library.notice.text()


def test_locked_file_is_retried_later(app, monkeypatch):
    monkeypatch.setattr(writer, "PAUSE", 0.01)
    app.service.set_text_files(True)
    f = app.root / "watch-progress.txt"
    f.write_bytes(writer.BOM)
    with open(f, "rb"):
        watch(app, "Harbour Lights", 60)
        assert "will retry" in app.library.notice.text()
    app.service.rescan()
    assert until(lambda: len(lines(app.root)) == 1)
    assert "Harbour" in (app.root / "watch-list.txt").read_text("utf-8-sig")


def test_a_killed_session_gets_its_line_at_the_next_start(app, tmp_path):
    data = tmp_path / "killed"
    data.mkdir()
    db = Database(str(data / "lastframe.db"))
    for name, value in (("root", app.root), ("text_files", 1), ("vlc_imported", 1)):
        db.set_setting(name, value)
    db.close()
    env = {**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")}
    command = [sys.executable, "-m", "lastframe", "--data", str(data)]
    p = subprocess.Popen(command + [str(app.root / NAME)], env=env)
    wait(8000)
    assert lines(app.root) == []
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=True)
    p.wait()
    p = subprocess.Popen(command, env=env)
    try:
        assert until(lambda: len(lines(app.root)) == 1)
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        p.wait()
    assert 1 <= lines(app.root)[0].position <= 9


@needs_tracker
def test_vlc_and_lastframe_both_end_up_in_the_list(app, tmp_path):
    app.service.set_text_files(True)
    watch(app, "Harbour Lights", 60)
    other = app.root / "Night Signal S01" / "S01E01-The Door.mkv"
    ini = tmp_path / "vlc.ini"
    ini.write_text(f"[RecentsMRL]\nlist={other.as_uri()}\ntimes=45000\n", "utf-8")
    listing = app.root / "watch-list.txt"
    run_tracker(app.root, listing, tmp_path, "vlc.ini", "-ElapsedMs", "60000", "-SawVideo")
    theirs = listing.read_bytes()
    assert b"Harbour Lights (2024)" in theirs and b"Stopped at 0:00:45" in theirs
    writer.rebuild_list(str(app.root))
    assert listing.read_bytes() == theirs
    # and the time from VLC reaches Lastframe
    assert until(lambda: app.db.video(str(other))["position"] == 45)
