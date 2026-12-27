"""Runs the real window for a test: drive.py <data folder> <video> [seek seconds] [play seconds]
Prints JSON: where playback first landed, where it was at closing, and drop counts."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from lastframe.db import Database
from lastframe.player.window import PlayerWindow

data, video = sys.argv[1:3]
early = len(sys.argv) > 3 and sys.argv[3].startswith("early:")    # seek before the file is open
seek = float(sys.argv[3].removeprefix("early:")) if len(sys.argv) > 3 and sys.argv[3] != "-" else None
play = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
os.makedirs(data, exist_ok=True)
app = QApplication([])
db = Database(os.path.join(data, "lastframe.db"))
db.recover()
w = PlayerWindow(db, ao="null")
out = {}


def landed():
    if "first" not in out:
        out["first"] = w.player.mpv.time_pos
        if seek is not None and not early:
            w.seek(seek)
        QTimer.singleShot(int(play * 1000), stop)


def stop():
    m = w.player.mpv
    out.update(end=m.time_pos, hwdec=m.hwdec_current, vo=m.current_vo, codec=m.video_format,
               size=[m.width, m.height], fps=m.container_fps, dropped=m.frame_drop_count,
               decoder_dropped=m.decoder_frame_drop_count, status=w.status.text(), button=w.play_button.text(), stopped_at=w.recorder.stopped_at)
    w.close()


w.player.landed.connect(landed)
QTimer.singleShot(int(play * 1000) + 15000, lambda: (out.update(timeout=w.status.text()), w.close()))
w.show()
w.open(video)
if early:
    w.player.mpv.wait_for_property("path", lambda p: p is not None)
    w.seek(seek)
app.exec()
db.close()
print(json.dumps(out))
