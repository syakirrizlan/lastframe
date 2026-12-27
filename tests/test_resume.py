import os
import subprocess
import sys

import pytest

from lastframe import paths
from lastframe.db import Database
from lastframe.resume import Recorder, start_position


class FakePlayer:
    path = position = duration = None

    def snapshot(self):
        return self.path, self.position, self.duration


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "data" / "t.db"))
    yield d
    d.close()


@pytest.fixture
def video(tmp_path):
    def make(name):
        p = tmp_path / name
        p.write_bytes(b"x" * 10)
        return str(p)
    return make


def play(rec, player, path, position, duration=7200.0):
    start = rec.open(path)
    player.path, player.position, player.duration = path, position, duration
    rec.playback_ready()
    return start


@pytest.mark.parametrize("pos", [0.5, 10.0, 2400.0, 7170.0])
def test_any_position_is_saved_and_resumed(db, video, pos):
    p, player = video("Film [2021] ~ it's (a) “test”,  x.mp4"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    assert play(rec, player, p, pos) == 0
    rec.close()
    start = rec.open(p)
    if pos / 7200 >= 0.93:    # finished: starts over, and offers the exact old place
        assert (start, rec.stopped_at) == (0, pos)
    else:
        assert (start, rec.stopped_at) == (pos, 0)


def test_short_video_is_remembered(db, video):
    p, player = video("short.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 12.0, duration=40.0)
    rec.close()
    assert rec.open(p) == 12.0


def test_the_very_end_starts_over_but_keeps_the_time(db, video):
    p, player = video("a.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 7199.9)
    rec.close()
    assert db.video(p)["position"] == 7199.9
    assert rec.open(p) == 0


def test_nothing_saved_before_playback_lands(db, video):
    p, player = video("a.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 500.0)
    rec.close()
    rec.open(p)
    player.position = 0.0
    assert rec.save() is None
    rec.close()
    assert db.video(p)["position"] == 500.0


def test_failed_open_keeps_the_old_time(db, video):
    p, player = video("a.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 500.0)
    rec.close()
    rec.open(p)
    player.path = player.position = None
    rec.close()
    assert db.video(p)["position"] == 500.0


def test_switching_never_mixes_up_two_videos(db, video):
    a, b, player = video("a.mkv"), video("b.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, a, 1000.0)
    rec.open(b)
    rec.playback_ready()          # late event; the player still reports a
    assert rec.save() is None
    assert db.video(a)["position"] == 1000.0
    assert db.video(b)["position"] is None


def test_history_keeps_the_old_stop_after_a_restart(db, video):
    p, player = video("a.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 6900.0)
    rec.close()
    play(rec, player, p, 5.0)
    rec.close()
    assert [r["position"] for r in db.con.execute("SELECT position FROM sessions ORDER BY id")] == [6900.0, 5.0]


def test_path_case_does_not_matter(db, video):
    p, player = video("Movie.mkv"), FakePlayer()
    rec = Recorder(db, player.snapshot)
    play(rec, player, p, 77.0)
    rec.close()
    assert rec.open(p.upper()) == 77.0


def test_killed_process_keeps_last_save_and_is_recovered(tmp_path, video):
    p, file = video("a.mkv"), str(tmp_path / "k.db")
    code = (
        "import os,sys;from lastframe.db import Database;from lastframe.resume import Recorder;"
        "p=sys.argv[1];r=Recorder(Database(sys.argv[2]),lambda:(p,123.4,7200.0));"
        "r.open(p);r.playback_ready();r.save();os._exit(9)"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    assert subprocess.run([sys.executable, "-c", code, p, file], env=env).returncode == 9
    db = Database(file)
    assert db.video(p)["position"] == 123.4
    assert [r["position"] for r in db.recover()] == [123.4]
    assert db.recover() == []
    assert db.con.execute("SELECT crashed FROM sessions").fetchone()[0] == 1
    db.close()


def test_long_paths(tmp_path, db):
    folder = str(tmp_path / ("d" * 120) / ("e" * 120))
    os.makedirs(paths.extended(folder))
    p = os.path.join(folder, "f" * 60 + ".mkv")
    assert len(p) > 260
    with open(paths.extended(p), "wb") as f:
        f.write(b"abc")
    assert db.video(p)["size"] == 3
    assert paths.normal(paths.extended(p)) == p


def test_start_position_rules():
    assert start_position(None, None) == 0
    assert start_position(-1, 100) == 0
    assert start_position(50, None) == 50
