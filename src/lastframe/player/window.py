"""Stage 1 window: one video, with the controls below it."""
import os
import sqlite3

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QMainWindow, QPushButton, QSlider, QStackedWidget, QStyle, QVBoxLayout, QWidget,
)

from lastframe.player.mpv_player import Player
from lastframe.resume import Recorder

AUTOSAVE_MS = 5000
HIDE_CONTROLS_MS = 2500
STYLE = """
QMainWindow, QWidget { background: #181818; color: #E4E2D8; font: 10pt 'Segoe UI'; }
QPushButton { background: #2A2A28; border: 0; border-radius: 4px; padding: 7px 14px; }
QPushButton:hover { background: #3A3A37; }
QPushButton:disabled { color: #77756E; }
QSlider::groove:horizontal { height: 4px; background: #44433F; }
QSlider::sub-page:horizontal { background: #C8302A; }
QSlider#volume::sub-page:horizontal { background: #B0AEA5; }
QSlider::handle:horizontal { width: 12px; margin: -4px 0; border-radius: 6px; background: #E4E2D8; }
"""


def clock(seconds):
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}"


class ClickSlider(QSlider):
    """A slider that jumps to where you click."""

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def mousePressEvent(self, event):
        self.setSliderDown(True)
        self._follow(event)

    def mouseMoveEvent(self, event):
        self._follow(event)

    def mouseReleaseEvent(self, event):
        self._follow(event)
        self.setSliderDown(False)    # emits sliderReleased

    def _follow(self, event):
        self.setSliderPosition(QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), round(event.position().x()), self.width()))


class PlayerWindow(QMainWindow):
    opened = Signal(str)     # a video started
    left = Signal()          # back to the library, position saved
    session_ended = Signal()

    def __init__(self, db, icon=None, library=None, **mpv_options):
        super().__init__()
        self.setStyleSheet(STYLE)
        self.resize(1100, 700)
        self.setWindowTitle("Lastframe")
        if icon:
            self.setWindowIcon(QIcon(icon))

        self.video = QWidget()
        self.video.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.video.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.video.setStyleSheet("background: black")
        self.video.installEventFilter(self)
        self.controls = self._build_controls()
        body = QWidget()
        self.layout_ = QVBoxLayout(body)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(0)
        self.layout_.addWidget(self.video, 1)
        self.layout_.addWidget(self.controls)
        self.player_page = body
        self.library = library
        self.pages = QStackedWidget()
        self.pages.addWidget(body)
        if library:
            self.pages.addWidget(library)
            self.pages.setCurrentWidget(library)
        self.setCentralWidget(self.pages)

        self.player = Player(int(self.video.winId()), **mpv_options)
        self.recorder = Recorder(db, self.player.snapshot, self.session_ended.emit)
        self.db = db
        self.volume_bar.valueChanged.connect(self._volume_changed)
        self.volume_bar.setValue(db.setting("volume", 100))
        self._volume_changed(self.volume_bar.value())
        self.length = None
        self.wanted = None    # where playback should land after opening
        self.player.landed.connect(self._landed)
        self.player.failed.connect(self._failed)
        self.player.paused.connect(self._paused)
        self.player.position.connect(self._moved)
        self.player.duration.connect(self._set_length)

        self.autosave = QTimer(self, interval=AUTOSAVE_MS, timeout=self.save)
        self.autosave.start()
        self.mouse_at = QPoint()
        self.idle_ms = 0
        self.mouse_watch = QTimer(self, interval=150, timeout=self._watch_mouse)

        self.shortcuts = []
        for key, action in (
            ("Space", self.player.toggle_pause),
            ("Left", lambda: self.skip(-10)),
            ("Right", lambda: self.skip(10)),
            ("Up", lambda: self.volume_bar.setValue(self.volume_bar.value() + 5)),
            ("Down", lambda: self.volume_bar.setValue(self.volume_bar.value() - 5)),
            ("M", self.toggle_mute),
            ("F", self.toggle_fullscreen),
            ("Esc", self.back),
            ("Ctrl+O", self.choose_file),
        ):
            # Both the window and the floating fullscreen controls can have focus
            self.shortcuts.append(
                QShortcut(QKeySequence(key), self, action, context=Qt.ShortcutContext.ApplicationShortcut))
        self.pages.currentChanged.connect(self._page_changed)
        self._page_changed()

    def _page_changed(self):
        # In the library, keys like Space, M and F belong to the search box
        for s in self.shortcuts:
            s.setEnabled(self.pages.currentWidget() is self.player_page)

    def _build_controls(self):
        bar = QWidget()
        bar.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.open_button = QPushButton("Open", clicked=self.choose_file)
        self.library_button = QPushButton("Library", clicked=self.show_library)
        self.library_button.setVisible(False)
        self.play_button = QPushButton("Play", clicked=lambda: self.player.toggle_pause())
        self.restart_button = QPushButton("Start from beginning", clicked=self.start_from_beginning)
        self.full_button = QPushButton("Fullscreen", clicked=self.toggle_fullscreen)
        self.seek_bar = ClickSlider()
        self.seek_bar.setEnabled(False)
        self.seek_bar.sliderReleased.connect(lambda: self.seek(self.seek_bar.value() / 1000))
        self.seek_bar.sliderMoved.connect(self._show_time)
        self.mute_button = QPushButton("Mute", clicked=self.toggle_mute)
        self.volume_bar = ClickSlider()
        self.volume_bar.setObjectName("volume")
        self.volume_bar.setRange(0, 100)
        self.volume_bar.setFixedWidth(110)
        self.volume_label = QLabel()
        self.volume_label.setFixedWidth(42)
        self.time_label = QLabel("0:00:00 / 0:00:00")
        self.status = QLabel("Open a video to start.")
        buttons = QHBoxLayout()
        for w in (self.library_button, self.open_button, self.play_button, self.restart_button, self.full_button):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            buttons.addWidget(w)
        buttons.addWidget(self.status, 1)
        self.mute_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for w in (self.mute_button, self.volume_bar, self.volume_label, self.time_label):
            buttons.addWidget(w)
        box = QVBoxLayout(bar)
        box.setContentsMargins(14, 10, 14, 12)
        box.addWidget(self.seek_bar)
        box.addLayout(buttons)
        return bar

    # Opening and saving

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open video", "", "Videos (*.mkv *.mp4);;All files (*)")
        if path:
            self.open(path)

    def open(self, path):
        try:
            start = self.recorder.open(path)
        except (OSError, sqlite3.Error) as error:
            self.status.setText(f"Could not open: {error}")
            self.pages.setCurrentWidget(self.player_page)
            return
        self.wanted = start
        self.library_button.setVisible(self.library is not None)
        self.pages.setCurrentWidget(self.player_page)
        self.setWindowTitle(f"{os.path.basename(path)} - Lastframe")
        self.status.setText(f"Resuming at {clock(start)}" if start else "")
        self.play_button.setText("Pause")
        self.player.open(path, start)
        self.opened.emit(self.recorder.path)
        QTimer.singleShot(4000, lambda: self._clear_status("Resuming at"))

    def save(self):
        try:
            return self.recorder.save()
        except sqlite3.Error as error:
            self.status.setText(f"Position NOT saved: {error}")

    def show_library(self):
        """Stop, save, and go back to the library."""
        self.leave_fullscreen()
        try:
            self.recorder.close()
        except sqlite3.Error as error:
            self.status.setText(f"Position NOT saved: {error}")
            return
        self.player.stop()
        self.setWindowTitle("Lastframe")
        self.pages.setCurrentWidget(self.library)
        self.left.emit()

    def back(self):
        if self.isFullScreen():
            self.leave_fullscreen()
        elif self.library:
            self.show_library()

    def _clear_status(self, prefix):
        if self.status.text().startswith(prefix):
            self.status.clear()

    def seek(self, seconds):
        self.wanted = None
        self._clear_status("Asked for")
        self.player.seek(seconds)

    def skip(self, seconds):
        self.wanted = None
        self._clear_status("Asked for")
        self.player.skip(seconds)

    def start_from_beginning(self):
        self.seek(0)
        self.player.mpv.pause = False

    # Volume

    def _volume_changed(self, percent):
        self.player.mpv.volume = percent
        self._set_mute(False)

    def toggle_mute(self):
        self._set_mute(not self.player.mpv.mute)

    def _set_mute(self, muted):
        self.player.mpv.mute = muted
        self.mute_button.setText("Unmute" if muted else "Mute")
        self.volume_label.setText("Muted" if muted else f"{self.volume_bar.value()}%")

    # Player signals

    def _landed(self):
        path, position, _ = self.player.snapshot()
        if path is None or self.recorder.path is None:
            return
        if not self.recorder.ready:
            self.recorder.playback_ready()
            self.player.let_clicks_through()
            if None not in (position, self.wanted) and abs(position - self.wanted) > 1.5:
                self.status.setText(
                    f"Asked for {clock(self.wanted)}, but the file could only start at {clock(position)}. "
                    "It may be damaged or incomplete.")
                return    # keep the stored time until playback moves on
        self.save()

    def _failed(self, reason):
        self.status.setText(f"This file cannot be played ({reason}). It may be damaged or incomplete.")

    def _paused(self, paused):
        self.play_button.setText("Play" if paused else "Pause")
        if paused:
            self.save()

    def _moved(self, seconds):
        if seconds is not None and not self.seek_bar.isSliderDown():
            self.seek_bar.setValue(int(seconds * 1000))
            self._show_time(int(seconds * 1000))

    def _set_length(self, seconds):
        self.length = seconds
        self.seek_bar.setEnabled(bool(seconds))
        self.seek_bar.setMaximum(int((seconds or 0) * 1000))

    def _show_time(self, ms):
        self.time_label.setText(f"{clock(ms / 1000)} / {clock(self.length)}")

    # Fullscreen: the controls become their own small window above the video

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.leave_fullscreen()
            return
        self.was_maximized = self.isMaximized()
        self.layout_.removeWidget(self.controls)
        self.controls.setParent(self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.showFullScreen()
        self.idle_ms = 0
        self.mouse_watch.start()

    def leave_fullscreen(self):
        if not self.isFullScreen():
            return
        self.mouse_watch.stop()
        self.controls.hide()
        self.controls.setParent(self.player_page, Qt.WindowType.Widget)
        self.layout_.addWidget(self.controls)
        self.controls.show()
        self.video.unsetCursor()
        self.showMaximized() if self.was_maximized else self.showNormal()

    def _watch_mouse(self):
        at = QCursor.pos()
        moved, self.mouse_at = at != self.mouse_at, at
        busy = self.controls.isVisible() and self.controls.geometry().contains(at)
        self.idle_ms = 0 if moved or busy or self.seek_bar.isSliderDown() else self.idle_ms + 150
        if self.idle_ms < HIDE_CONTROLS_MS and self.isActiveWindow() | self.controls.isActiveWindow():
            if not self.controls.isVisible():
                screen = self.screen().geometry()
                height = self.controls.sizeHint().height()
                self.controls.setGeometry(screen.x(), screen.bottom() + 1 - height, screen.width(), height)
                self.controls.show()
                self.activateWindow()
            self.video.unsetCursor()
        else:
            self.controls.hide()
            self.video.setCursor(Qt.CursorShape.BlankCursor)

    def eventFilter(self, watched, event):
        if watched is self.video and event.type() == QEvent.Type.MouseButtonDblClick:
            self.toggle_fullscreen()
            return True
        return super().eventFilter(watched, event)

    # Closing: save first, then stop mpv

    def finish(self):
        self.autosave.stop()
        self.mouse_watch.stop()
        try:
            self.recorder.close()
            self.db.set_setting("volume", self.volume_bar.value())
        except sqlite3.Error as error:
            print(f"Position not saved: {error}")

    def closeEvent(self, event):
        self.finish()
        self.player.shut_down()
        event.accept()
