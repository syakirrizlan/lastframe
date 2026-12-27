"""Start-up. Usage: python -m lastframe [video] [--data folder]"""
import argparse
import ctypes
import os
import sys

from PySide6.QtCore import QLockFile, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from lastframe import instance, openwith, paths, vlc_import
from lastframe.db import Database
from lastframe.library.service import Service
from lastframe.player.window import PlayerWindow
from lastframe.ui.library import ASSETS, LibraryPage


def build_window(db, data_dir, vlc_file=vlc_import.INI, **mpv_options):
    """The window with its library, connected and scanning."""
    service = Service(db, data_dir, vlc_file)
    page = LibraryPage(service)
    window = PlayerWindow(db, icon=os.path.join(ASSETS, "lastframe.ico"), library=page, **mpv_options)
    page.play.connect(window.open)
    page.root_chosen.connect(service.set_root)
    page.open_file.connect(window.choose_file)

    def next_episode(path):
        item = service.next_episode(path)
        return item and (item.row["path"], f"{item.title.code}  {item.title.episode_title}".rstrip())
    window.next_episode = next_episode

    def opened(path):
        service.playing = path

    def left():
        service.playing = None
        page.refresh()
        service.rescan()
    window.opened.connect(opened)
    window.left.connect(left)
    window.session_ended.connect(service.write_lines)
    window.service = service
    service.start()
    return window


def main():
    parser = argparse.ArgumentParser(prog="lastframe")
    parser.add_argument("video", nargs="?")
    parser.add_argument("--data", default=paths.data_dir(), help="folder for the database")
    args = parser.parse_args()

    video = args.video and paths.normal(args.video)
    if openwith.available:
        openwith.follow_move()
    else:    # otherwise the taskbar shows Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Lastframe")
    app = QApplication(sys.argv[:1])
    os.makedirs(args.data, exist_ok=True)
    lock = QLockFile(os.path.join(args.data, "lastframe.lock"))
    lock.setStaleLockTime(0)    # only a dead process makes the lock stale
    if not lock.tryLock(100):
        if instance.send(args.data, video):
            return 0
        QMessageBox.information(None, "Lastframe", "Lastframe is already open, but it does not answer.")
        return 1
    db = Database(os.path.join(args.data, "lastframe.db"))
    db.recover()
    window = build_window(db, args.data)
    # Windows is shutting down or signing out
    app.commitDataRequest.connect(lambda _: window.save())
    window.show()

    def asked(path):
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.raise_()
        window.activateWindow()
        if path:
            window.open(path)
    listener = instance.Listener(args.data)
    listener.asked.connect(asked)
    if video:
        window.open(video)
    code = app.exec()
    listener.close()
    window.service.stop()
    db.close()
    return code
