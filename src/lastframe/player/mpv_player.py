"""Thin wrapper around libmpv. Its callbacks arrive on another thread, so they
only emit Qt signals; everything else runs on the UI thread."""
import ctypes
import os

from PySide6.QtCore import QObject, Signal

from lastframe import paths

os.environ["PATH"] = paths.mpv_dir() + os.pathsep + os.environ["PATH"]
import mpv  # noqa: E402  (needs the DLL folder on PATH first)

user32 = ctypes.WinDLL("user32")
user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
user32.FindWindowExW.restype = ctypes.c_void_p
user32.EnableWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]


class Player(QObject):
    landed = Signal()            # after opening or seeking, the new position is real
    failed = Signal(str)
    paused = Signal(bool)
    position = Signal(object)    # seconds or None
    duration = Signal(object)
    ended = Signal()             # played to the end

    def __init__(self, window_id, **options):
        super().__init__()
        self.window_id = window_id
        settings = dict(
            wid=str(window_id), config=False, osc=False, input_default_bindings=False,
            input_vo_keyboard=False, hwdec="auto-safe", hr_seek="yes", keep_open="yes",
            save_position_on_quit=False, resume_playback=False, ytdl=False,
        )
        settings.update(options)
        self.mpv = mpv.MPV(**settings)
        self.mpv.observe_property("pause", lambda _, v: self.paused.emit(bool(v)))
        self.mpv.observe_property("time-pos", lambda _, v: self.position.emit(v))
        self.mpv.observe_property("duration", lambda _, v: self.duration.emit(v))
        self.mpv.observe_property("eof-reached", lambda _, v: v and self.ended.emit())
        self.mpv.register_event_callback(self._event)

    def _event(self, event):
        name = event.event_id.value
        if name == mpv.MpvEventID.PLAYBACK_RESTART:
            self.landed.emit()
        elif name == mpv.MpvEventID.END_FILE and event.data.reason == mpv.MpvEventEndFile.ERROR:
            self.failed.emit(mpv.ErrorCode.human_readable(event.data.error))

    def open(self, path, start):
        # Track choices are per file; without this the last one would carry over by number
        self.mpv.loadfile(paths.normal(path), start=f"{start:.3f}", aid="auto", sid="auto")
        self.mpv.pause = False

    def stop(self):
        self.mpv.command("stop")

    def snapshot(self):
        return self.mpv.path, self.mpv.time_pos, self.mpv.duration

    def tracks(self, kind):
        """kind is "audio" or "sub"."""
        return [t for t in self.mpv.track_list or [] if t["type"] == kind]

    def select(self, kind, track_id):
        setattr(self.mpv, "aid" if kind == "audio" else "sid", "no" if track_id is None else track_id)

    def load_subtitle(self, file):
        """Load and show a subtitle file. Returns False if mpv cannot read it."""
        try:
            self.mpv.command("sub-add", paths.normal(file), "select")
            return True
        except SystemError:
            return False

    @property
    def at_end(self):
        return bool(self.mpv.eof_reached)

    def let_clicks_through(self):
        """Disable mpv's own child window so mouse and keyboard stay with Qt."""
        child = user32.FindWindowExW(self.window_id, None, "mpv", None)
        if child:
            user32.EnableWindow(child, 0)

    def toggle_pause(self):
        self.mpv.pause = not self.mpv.pause

    def seek(self, seconds):
        self._seek(max(0.0, seconds), "absolute+exact")

    def skip(self, seconds):
        self._seek(seconds, "relative+exact")

    def _seek(self, seconds, mode):
        try:
            self.mpv.command("seek", seconds, mode)
        except SystemError:
            pass    # nothing is open

    def shut_down(self):
        self.mpv.terminate()
