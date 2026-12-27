"""Drives the real window and libmpv with a generated two-hour clip."""
import json
import os
import subprocess
import sys
import time

import pytest

from lastframe.db import Database

HERE = os.path.dirname(__file__)
LENGTH = 7200


@pytest.fixture(scope="session")
def clip(tmp_path_factory):
    from lastframe.player.mpv_player import mpv
    out = tmp_path_factory.mktemp("clips") / "It's [a] ~ “test” (2024),  x265.mkv"
    m = mpv.MPV(o=str(out), ovc="libx264", ovcopts="preset=ultrafast,g=250", of="matroska", config=False)
    m.play(f"av://lavfi:testsrc=size=160x90:rate=5:duration={LENGTH}")
    m.wait_for_playback()
    m.terminate()
    assert out.stat().st_size > 100_000
    return str(out)


def drive(data, video, *args):
    r = subprocess.run([sys.executable, os.path.join(HERE, "drive.py"), str(data), video, *map(str, args)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.splitlines()[-1])


@pytest.mark.parametrize("stop_at", [10, 2400, LENGTH - 30])
def test_close_and_reopen_resumes_within_a_second(tmp_path, clip, stop_at):
    first = drive(tmp_path, clip, stop_at, 1.5)
    assert abs(first["end"] - stop_at) < 3
    again = drive(tmp_path, clip)
    if stop_at / LENGTH >= 0.93:    # finished: starts over, and offers the old place
        assert again["first"] < 1 and abs(again["stopped_at"] - first["end"]) < 1
    else:
        assert abs(again["first"] - first["end"]) < 1
    assert again["button"] == "Pause"
    assert "damaged" not in again["status"]


def test_seeking_while_opening_is_not_called_damage(tmp_path, clip):
    out = drive(tmp_path, clip, "early:2400", 1)
    assert "damaged" not in out["status"]


def test_killing_the_app_loses_at_most_about_five_seconds(tmp_path, clip):
    drive(tmp_path, clip, 1000, 0.5)
    env = {**os.environ, "PYTHONPATH": os.path.join(HERE, "..", "src")}
    app = subprocess.Popen([sys.executable, "-m", "lastframe", clip, "--data", str(tmp_path)], env=env)
    time.sleep(13)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], capture_output=True, check=True)
    killed = time.time()
    app.wait()
    db = Database(str(tmp_path / "lastframe.db"))
    row = db.video(clip)
    from datetime import datetime
    age = killed - datetime.fromisoformat(row["updated_at"]).timestamp()
    assert row["position"] > 1004    # autosaves happened, not just the opening one
    assert age < 6.5                 # timestamps are whole seconds
    db.close()
    assert abs(drive(tmp_path, clip)["first"] - row["position"]) < 1


def test_unplayable_file_reports_and_keeps_time(tmp_path):
    bad = tmp_path / "empty.mkv"
    bad.write_bytes(b"\0" * 100_000)
    out = drive(tmp_path / "d", str(bad), "-", -13)
    assert "cannot be played" in out["timeout"]
