"""The library's background work: watching the folder, scanning, checking files, making stills.
Disk work happens on other threads; the database is only used on the UI thread."""
import ctypes
import itertools
import os
import queue
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage

from lastframe import paths, vlc_import
from lastframe.library import index
from lastframe.library.scan import looks_incomplete, scan
from lastframe.player.mpv_player import mpv
from lastframe.textfiles import writer

SCAN, STILL, CHECK = range(3)       # also the order of importance
SETTLE_MS = 1500                    # wait for a burst of file changes to end
VERIFY_MS = 3000                    # the tracker may have overwritten our line at the same moment
RESCAN_MS = 10 * 60 * 1000          # in case Windows misses a change
STILL_WIDTH = 320

kernel32 = ctypes.WinDLL("kernel32")
kernel32.FindFirstChangeNotificationW.restype = ctypes.c_void_p
kernel32.FindFirstChangeNotificationW.argtypes = [ctypes.c_wchar_p, ctypes.c_int, ctypes.c_uint]
for f in ("FindNextChangeNotification", "FindCloseChangeNotification"):
    getattr(kernel32, f).argtypes = [ctypes.c_void_p]
kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
NAMES_AND_SIZES = 0x1 | 0x2 | 0x8
INVALID = ctypes.c_void_p(-1).value


def grab_still(path, seconds, target):
    """Save the frame at `seconds`. Returns the video's duration."""
    player = mpv.MPV(vo="null", ao="null", aid="no", sid="no", config=False, pause=True, hr_seek="yes", hwdec="no",
                     start=f"{seconds:.3f}", vf=f"lavfi=[scale={STILL_WIDTH}:-2]", ytdl=False)
    try:
        ready = threading.Event()

        @player.event_callback("playback-restart", "end-file")
        def _(event):
            ready.set()
        player.play(paths.normal(path))
        if not ready.wait(20):
            return None
        duration = player.duration
        if duration:
            part = target + ".part.jpg"
            player.command("screenshot-to-file", part, "video")
            if not QImage(part).isNull():
                os.replace(part, target)
        return duration
    except (SystemError, OSError, mpv.ShutdownError):
        return None
    finally:
        player.terminate()


def _inside(path, root):
    return os.path.normcase(path).startswith(os.path.normcase(root).rstrip("\\") + "\\")


class Service(QObject):
    changed = Signal()               # the library on screen should be rebuilt
    unavailable = Signal(str)
    text_files_failed = Signal(str)
    _scanned = Signal(str, object)
    _still_made = Signal(int, object)
    _checked = Signal(int, float, bool)
    _touched = Signal()

    def __init__(self, db, data_dir, vlc_file=vlc_import.INI):
        super().__init__()
        self.db = db
        self.vlc_file = vlc_file
        self.stills = os.path.join(data_dir, "stills")
        os.makedirs(self.stills, exist_ok=True)
        self.root = db.setting("root", "")
        self.playing = None          # path being played; heavy disk work waits meanwhile
        self.jobs = queue.PriorityQueue()
        self.order = itertools.count()
        self.asked = set()
        self.recent_lines = []       # (session, folder, line) written a moment ago
        self.stopping = threading.Event()
        for signal, slot in ((self._scanned, self._use_scan), (self._still_made, self._use_still),
                             (self._checked, self._use_check)):
            signal.connect(slot, Qt.ConnectionType.QueuedConnection)
        self.settle = QTimer(self, singleShot=True, interval=SETTLE_MS, timeout=self.rescan)
        # Not restarted by each change, so constant changes cannot postpone the scan for ever
        self._touched.connect(lambda: self.settle.isActive() or self.settle.start(),
                              Qt.ConnectionType.QueuedConnection)
        self.regular = QTimer(self, interval=RESCAN_MS, timeout=self.rescan)
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.watcher = threading.Thread(target=self._watch, daemon=True)

    # The tracker's text files

    @property
    def text_files(self):
        return bool(self.db.setting("text_files", 0))

    def set_text_files(self, on):
        self.db.set_setting("text_files", int(on))
        if on:
            self.write_lines()

    def write_lines(self):
        """Write the line of every ended session that has none yet. A failure is retried at the next scan."""
        if not self.text_files or not self.root:
            return
        wrote = False
        for s in self.db.lines_due():
            if not _inside(s["path"], self.root):
                self.db.line_written(s["id"])    # the tracker only covers the library folder
                continue
            if not os.path.exists(paths.extended(s["path"])):
                continue    # drive unplugged, or moved and not scanned yet
            finished = bool(s["duration"]) and s["position"] >= self.db.finished_at * s["duration"]
            line = writer.session_line(s["updated_at"], writer.status(s["position"], s["duration"], finished), s["path"])
            folder = os.path.dirname(s["path"])
            try:
                writer.add_line(folder, line)
            except OSError as error:
                self.text_files_failed.emit(f"Could not write {writer.FILE_NAME}, will retry: {error.strerror or error}")
                continue
            self.db.line_written(s["id"])
            self.recent_lines.append((s["id"], folder, line))
            wrote = True
        if wrote or self.db.setting("list_due", 0):
            self.db.set_setting("list_due", 1)
            try:
                writer.rebuild_list(self.root)
                self.db.set_setting("list_due", 0)
            except OSError as error:
                self.text_files_failed.emit(f"Could not write {writer.LIST_NAME}, will retry: {error.strerror or error}")
        if wrote and not self.stopping.is_set():
            QTimer.singleShot(VERIFY_MS, self._verify_lines)

    def _verify_lines(self):
        """Put lines that disappeared back in the queue, so they get the same retries as new ones."""
        if self.stopping.is_set():
            return
        lines, self.recent_lines = self.recent_lines, []
        lost = False
        for session, folder, line in lines:
            try:
                if writer.has_line(folder, line):
                    continue
            except OSError:
                pass    # locked right now; adding a line that is already there does nothing
            self.db.line_lost(session)
            lost = True
        if lost:
            self.write_lines()

    def start(self):
        self.worker.start()
        self.watcher.start()
        self.regular.start()
        self.rescan()

    def stop(self):
        self.stopping.set()
        self.settle.stop()
        self.regular.stop()
        self._add(SCAN, None)
        for t in (self.worker, self.watcher):
            if t.is_alive():
                t.join(25)

    def set_root(self, folder):
        self.root = paths.normal(folder)
        self.db.set_setting("root", self.root)
        self.rescan()

    def rescan(self):
        if self.root:
            self._add(SCAN, self.root)

    def view(self):
        return index.build(self.db.videos(), self.root) if self.root else index.Library([], [], [], [])

    def next_episode(self, path):
        """The Item after this episode in its series, or None."""
        for s in self.view().series:
            for i, e in enumerate(s.episodes[:-1]):
                if any(paths.same(c["path"], path) for c in e.copies):
                    return s.episodes[i + 1]
        return None

    # What the screen asks for

    def still(self, row):
        """The picture of where this video stopped, or None while it is being made."""
        if row["incomplete"] or not row["position"]:
            return None
        target = self._still_file(row["id"], row["position"])
        done = os.path.exists(target)
        if (not done or not row["duration"]) and target not in self.asked:
            self.asked.add(target)
            self._add(STILL, (row["id"], row["path"], row["position"], target))
        return target if done else None

    def _still_file(self, video, seconds):
        return os.path.join(self.stills, f"{video}-{int(seconds)}.jpg")

    # Other threads

    def _add(self, kind, job):
        self.jobs.put((kind, next(self.order), job))

    def _work(self):
        while not self.stopping.is_set():
            item = self.jobs.get()
            kind, _, job = item
            if self.stopping.is_set():
                return
            if kind != SCAN and self.playing:
                self.jobs.put(item)
                time.sleep(0.5)
                continue
            if kind == SCAN:
                self._scanned.emit(job, scan(job))
            elif kind == STILL:
                video, path, seconds, target = job
                self._still_made.emit(video, grab_still(path, seconds, target))
            else:
                video, path, size, mtime = job
                try:
                    self._checked.emit(video, mtime, looks_incomplete(path, size))
                except OSError:
                    pass

    def _watch(self):
        """One recursive watch on the root, so folders inside stay free to be moved and renamed."""
        while not self.stopping.is_set():
            root = self.root
            handle = kernel32.FindFirstChangeNotificationW(root, 1, NAMES_AND_SIZES) if root else INVALID
            if handle in (None, INVALID):
                self.stopping.wait(5)
                if self.root and os.path.isdir(self.root):
                    self._touched.emit()
                continue
            while not self.stopping.is_set() and self.root == root:
                if kernel32.WaitForSingleObject(handle, 500) == 0:
                    self._touched.emit()
                    if not kernel32.FindNextChangeNotification(handle):
                        break
            kernel32.FindCloseChangeNotification(handle)

    # Results, back on the UI thread

    def _use_scan(self, root, result):
        if root != self.root or self.stopping.is_set():
            return
        if result is None:
            self.unavailable.emit(root)
            return
        before = self._fingerprint()
        index.sync(self.db, result)
        if not self.db.setting("vlc_imported", 0):
            entries, modified = vlc_import.read(self.vlc_file)
            if entries:
                index.import_vlc(self.db, entries, modified)
            self.db.set_setting("vlc_imported", 1)
        index.apply_progress(self.db, result.progress, self.playing)
        self.write_lines()    # after a crash, or when an earlier try failed
        for r in self.db.videos():
            check = ("check", r["id"], r["mtime"])
            if r["present"] and r["incomplete"] is None and check not in self.asked:
                self.asked.add(check)
                self._add(CHECK, (r["id"], r["path"], r["size"], r["mtime"]))
        if self._fingerprint() != before:
            self.changed.emit()

    def _fingerprint(self):
        return [tuple(r) for r in self.db.videos()]

    def _use_still(self, video, duration):
        if self.stopping.is_set():
            return
        if duration:
            self.db.set_duration(video, duration)
        row = next((r for r in self.db.videos() if r["id"] == video), None)
        if row and row["position"]:
            keep = os.path.basename(self._still_file(video, row["position"]))
            for f in os.listdir(self.stills):
                if f.startswith(f"{video}-") and f != keep:
                    os.remove(os.path.join(self.stills, f))
        self.changed.emit()

    def _use_check(self, video, mtime, incomplete):
        if self.stopping.is_set():
            return
        self.db.update(video, incomplete=int(incomplete))
        if incomplete:
            self.changed.emit()
