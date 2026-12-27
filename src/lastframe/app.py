"""Start-up. Usage: python -m lastframe [video] [--data folder]"""
import argparse
import ctypes
import os
import sys

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from lastframe import paths
from lastframe.db import Database
from lastframe.player.window import PlayerWindow

ICON = os.path.join(os.path.dirname(__file__), "..", "..", "assets", "lastframe.ico")


def main():
    parser = argparse.ArgumentParser(prog="lastframe")
    parser.add_argument("video", nargs="?")
    parser.add_argument("--data", default=paths.data_dir(), help="folder for the database")
    args = parser.parse_args()

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lastframe")
    app = QApplication(sys.argv[:1])
    os.makedirs(args.data, exist_ok=True)
    lock = QLockFile(os.path.join(args.data, "lastframe.lock"))
    lock.setStaleLockTime(0)    # only a dead process makes the lock stale
    if not lock.tryLock(100):
        QMessageBox.information(None, "Lastframe", "Lastframe is already open.")
        return 1
    db = Database(os.path.join(args.data, "lastframe.db"))
    db.recover()
    window = PlayerWindow(db, icon=os.path.abspath(ICON))
    # Windows is shutting down or signing out
    app.commitDataRequest.connect(lambda _: window.save())
    window.show()
    if args.video:
        window.open(paths.normal(args.video))
    code = app.exec()
    db.close()
    return code
