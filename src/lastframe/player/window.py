"""The main window: the library page, and the player with its controls below the video."""
import json
import os
import sqlite3

from PySide6.QtCore import QEvent, QLocale, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCursor, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QPushButton, QSlider,
    QStackedWidget, QStyle, QVBoxLayout, QWidget,
)

from lastframe.player import tracks
from lastframe.player.mpv_player import Player
from lastframe.resume import Recorder
from lastframe.timecode import clock, parse_time

AUTOSAVE_MS = 5000
HIDE_CONTROLS_MS = 2500
NEXT_EPISODE_SECONDS = 10
RESUME_OFFER_SECONDS = 30
STYLE = """
QMainWindow, QWidget { background: #181818; color: #E4E2D8; font: 10pt 'Segoe UI'; }
QPushButton { background: #2A2A28; border: 0; border-radius: 4px; padding: 7px 14px; }
QPushButton:hover { background: #3A3A37; }
QPushButton:disabled { color: #77756E; }
QPushButton#main { background: #E4E2D8; color: #181818; }
QPushButton::menu-indicator { image: none; }
QMenu { background: #2A2A28; border: 1px solid #44433F; padding: 4px; }
QMenu::item { background: transparent; padding: 6px 28px 6px 24px; }
QMenu::item:selected { background: #44433F; }
QMenu::item:disabled { color: #8C8A82; }
QMenu::separator { height: 1px; background: #44433F; margin: 4px; }
QSlider::groove:horizontal { height: 4px; background: #44433F; }
QSlider::sub-page:horizontal { background: #C8302A; }
QSlider#volume::sub-page:horizontal { background: #B0AEA5; }
QSlider::handle:horizontal { width: 12px; margin: -4px 0; border-radius: 6px; background: #E4E2D8; }
"""


def track_name(track):
    """Such as "English, Commentary (AC3 5.1)"."""
    code = track.get("lang")
    language = QLocale.codeToLanguage(code.split("-")[0]) if code else QLocale.Language.AnyLanguage
    name = QLocale.languageToString(language) if language != QLocale.Language.AnyLanguage else code
    parts = [p for p in (name, track.get("title")) if p]
    codec = (track.get("codec") or "").replace("hdmv_pgs_subtitle", "PGS").replace("subrip", "SRT").upper()
    channels = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(track.get("demux-channel-count"), "")
    return f"{', '.join(parts) or 'Track ' + str(track['id'])} ({' '.join(x for x in (codec, channels) if x)})"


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
        self.next_episode = lambda path: None    # returns (path, label); set by the app when there is a library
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
        self.player.ended.connect(self._ended)

        self.autosave = QTimer(self, interval=AUTOSAVE_MS, timeout=self.save)
        self.autosave.start()
        self.offer_timer = QTimer(self, interval=1000, timeout=self._offer_tick)
        self.mouse_at = QPoint()
        self.idle_ms = 0
        self.mouse_watch = QTimer(self, interval=150, timeout=self._watch_mouse)

        self.shortcuts = []
        for key, action in (
            ("Space", self.toggle_pause),
            ("Left", lambda: self.skip(-10)),
            ("Right", lambda: self.skip(10)),
            ("Up", lambda: self.volume_bar.setValue(self.volume_bar.value() + 5)),
            ("Down", lambda: self.volume_bar.setValue(self.volume_bar.value() - 5)),
            ("M", self.toggle_mute),
            ("F", self.toggle_fullscreen),
            ("Esc", self.back),
            ("Ctrl+O", self.choose_file),
            ("Ctrl+T", self.go_to_time),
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
        self.library_button = QPushButton("Library", clicked=self.show_library)
        self.library_button.setVisible(False)
        self.play_button = QPushButton("Play", clicked=self.toggle_pause)
        self.restart_button = QPushButton("Start from beginning", clicked=self.start_from_beginning)
        self.audio_button = QPushButton("Audio")
        self.audio_menu = QMenu(self.audio_button, aboutToShow=self._fill_audio_menu)
        self.audio_button.setMenu(self.audio_menu)
        self.subtitle_button = QPushButton("Subtitles")
        self.subtitle_menu = QMenu(self.subtitle_button, aboutToShow=self._fill_subtitle_menu)
        self.subtitle_button.setMenu(self.subtitle_menu)
        self.more_button = QPushButton("More")
        more = QMenu(self.more_button)
        more.addAction("Go to time...\tCtrl+T", self.go_to_time)
        self.repeat_action = QAction("Repeat this video", more, checkable=True, toggled=self._set_repeat)
        more.addAction(self.repeat_action)
        more.addAction("Open file...\tCtrl+O", self.choose_file)
        self.more_button.setMenu(more)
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
        for w in (self.library_button, self.play_button, self.restart_button, self.audio_button, self.subtitle_button,
                  self.more_button, self.full_button):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            buttons.addWidget(w)
        buttons.addWidget(self.status, 1)
        self.mute_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for w in (self.mute_button, self.volume_bar, self.volume_label, self.time_label):
            buttons.addWidget(w)
        box = QVBoxLayout(bar)
        box.setContentsMargins(14, 10, 14, 12)
        self.offer_bar = QWidget()
        offer = QHBoxLayout(self.offer_bar)
        offer.setContentsMargins(0, 0, 0, 6)
        self.offer_label = QLabel()
        self.offer_label.setTextFormat(Qt.TextFormat.PlainText)
        self.offer_yes = QPushButton(clicked=self._offer_accepted)
        self.offer_yes.setObjectName("main")
        self.offer_no = QPushButton(clicked=self.hide_offer)
        offer.addWidget(self.offer_label, 1)
        for w in (self.offer_yes, self.offer_no):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            offer.addWidget(w)
        self.offer_bar.hide()
        box.addWidget(self.offer_bar)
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
        self.hide_offer()
        self.wanted = start
        self.library_button.setVisible(self.library is not None)
        self.pages.setCurrentWidget(self.player_page)
        self.setWindowTitle(f"{os.path.basename(path)} - Lastframe")
        self.status.setText(f"Resuming at {clock(start)}" if start else "")
        self.play_button.setText("Pause")
        self.player.open(path, start)
        self.opened.emit(self.recorder.path)
        stopped = self.recorder.stopped_at
        if stopped:
            self.offer("You finished this one. It is playing from the beginning.", f"Resume at {clock(stopped)}",
                       lambda: self.seek(stopped), "Dismiss", RESUME_OFFER_SECONDS)
        QTimer.singleShot(4000, lambda: self._clear_status("Resuming at"))

    def save(self):
        try:
            return self.recorder.save()
        except sqlite3.Error as error:
            self.status.setText(f"Position NOT saved: {error}")

    def show_library(self):
        """Stop, save, and go back to the library."""
        self.leave_fullscreen()
        self.hide_offer()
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
        self.hide_offer()
        self._clear_status("Asked for")
        ended = self.player.at_end
        self.player.seek(seconds)
        if ended:    # mpv paused by itself at the end
            self.player.mpv.pause = False

    def skip(self, seconds):
        self.wanted = None
        self.hide_offer()
        self._clear_status("Asked for")
        ended = self.player.at_end
        self.player.skip(seconds)
        if ended and seconds < 0:
            self.player.mpv.pause = False

    def toggle_pause(self):
        if self.player.at_end:
            self.start_from_beginning()
        else:
            self.player.toggle_pause()

    def start_from_beginning(self):
        self.seek(0)
        self.player.mpv.pause = False

    def go_to_time(self):
        if self.recorder.path is None or not self.length:
            return
        hint = f"Go to a time, up to {clock(self.length)}.\nExamples: 1:02:30, or 45:10, or 90 for 90 minutes."
        while True:
            text, ok = self.ask(hint)
            if not ok:
                return
            seconds = parse_time(text)
            if seconds is not None and seconds < self.length:
                self.seek(seconds)
                return
            hint = f"That is not a time in this video. It is {clock(self.length)} long.\nExamples: 1:02:30, 45:10, 90."

    def ask(self, hint):
        return QInputDialog.getText(self, "Go to time", hint)

    def _set_repeat(self, on):
        self.player.mpv.loop_file = "inf" if on else "no"
        self.hide_offer()

    # Offers: a line above the seek bar with a button, such as the next episode

    def offer(self, text, yes, action, no, seconds, then=None, countdown=False):
        """`then` runs when the time is up. Without it the offer just goes away."""
        self.offer_text, self.offer_action, self.offer_then = text, action, then
        self.offer_left, self.offer_countdown = seconds, countdown
        self.offer_yes.setText(yes)
        self.offer_no.setText(no)
        self._show_offer()
        self.offer_bar.show()
        self._place_controls()
        self.offer_timer.start()

    def _show_offer(self):
        self.offer_label.setText(self.offer_text + (f" in {self.offer_left}" if self.offer_countdown else ""))

    def _offer_tick(self):
        self.offer_left -= 1
        if self.offer_left > 0:
            self._show_offer()
            return
        then = self.offer_then
        self.hide_offer()
        if then:
            then()

    def _offer_accepted(self):
        action = self.offer_action
        self.hide_offer()
        action()

    def hide_offer(self):
        self.offer_timer.stop()
        if not self.offer_bar.isHidden():
            self.offer_bar.hide()
            self._place_controls()

    def _ended(self):
        # The signal may be late: another video could be open by now
        if self.recorder.path is None or not self.player.at_end:
            return
        self.save()
        following = self.next_episode(self.recorder.path)
        if following is None:
            return
        path, label = following
        auto = bool(self.db.setting("auto_next", 1))
        self.offer(f"Next: {label}", "Play now", lambda: self.open(path), "Cancel" if auto else "Dismiss",
                   NEXT_EPISODE_SECONDS if auto else 10 * 60, (lambda: self.open(path)) if auto else None, auto)

    # Audio and subtitles

    def _fill_audio_menu(self):
        self.audio_menu.clear()
        self._add_tracks(self.audio_menu, "audio")
        if self.audio_menu.isEmpty():
            self.audio_menu.addAction("No audio tracks").setEnabled(False)

    def _fill_subtitle_menu(self):
        menu = self.subtitle_menu
        menu.clear()
        off = menu.addAction("Off", lambda: self.choose_track("sub", None))
        off.setCheckable(True)
        off.setChecked(not any(t.get("selected") for t in self.player.tracks("sub")))
        self._add_tracks(menu, "sub")
        if self.recorder.path is None:
            return
        loaded = {os.path.normcase(os.path.normpath(t["external-filename"]))
                  for t in self.player.tracks("sub") if t.get("external-filename")}
        files = [f for f in tracks.subtitle_files(self.recorder.path) if os.path.normcase(f) not in loaded]
        if files:
            menu.addSeparator()
        for f in files:
            menu.addAction(os.path.basename(f).replace("&", "&&"), lambda f=f: self.choose_subtitle_file(f))
        menu.addSeparator()
        menu.addAction("Load a file...", self.browse_subtitles)

    def _add_tracks(self, menu, kind):
        for t in self.player.tracks(kind):
            name = os.path.basename(t["external-filename"]) if t.get("external-filename") else track_name(t)
            action = menu.addAction(name.replace("&", "&&"), lambda t=t: self.choose_track(kind, t))
            action.setCheckable(True)
            action.setChecked(bool(t.get("selected")))

    def choose_track(self, kind, track):
        self.player.select(kind, track and track["id"])
        self._remember(kind, tracks.remember(track))

    def choose_subtitle_file(self, file):
        if self.player.load_subtitle(file):
            self._remember("sub", {"file": os.path.basename(file)})
        else:
            self.status.setText(f"Could not read {os.path.basename(file)}")

    def browse_subtitles(self):
        kinds = " ".join("*" + t for t in tracks.SUBTITLE_TYPES)
        file, _ = QFileDialog.getOpenFileName(
            self, "Load subtitles", os.path.dirname(self.recorder.path), f"Subtitles ({kinds})")
        if file:
            self.choose_subtitle_file(file)

    def _remember(self, kind, choice):
        name = tracks.scope(self.recorder.path)
        stored = json.loads(self.db.setting(name, "{}"))
        self.db.set_setting(name, json.dumps({**stored, kind: choice}))

    def _apply_choices(self):
        """Use the tracks chosen earlier for this video or series."""
        for kind, choice in json.loads(self.db.setting(tracks.scope(self.recorder.path), "{}")).items():
            if choice.get("off"):
                self.player.select(kind, None)
                continue
            track = tracks.find(self.player.tracks(kind), choice)
            if track:
                if not track.get("selected"):
                    self.player.select(kind, track["id"])
            elif "file" in choice:
                files = tracks.subtitle_files(self.recorder.path)
                match = next((f for f in files if os.path.basename(f) == choice["file"]), None)
                if match:
                    self.player.load_subtitle(match)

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
            self._apply_choices()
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

    def offer_countdown_showing(self):
        return not self.offer_bar.isHidden() and self.offer_countdown

    def _place_controls(self):
        """In fullscreen the controls sit at the bottom of the screen, as high as they need to be."""
        if not self.isFullScreen():
            return
        self.controls.layout().activate()
        screen = self.screen().geometry()
        height = self.controls.sizeHint().height()
        self.controls.setGeometry(screen.x(), screen.bottom() + 1 - height, screen.width(), height)

    def _watch_mouse(self):
        at = QCursor.pos()
        moved, self.mouse_at = at != self.mouse_at, at
        busy = ((self.controls.isVisible() and self.controls.geometry().contains(at)) or self.offer_countdown_showing()
                or QApplication.activePopupWidget() is not None)
        self.idle_ms = 0 if moved or busy or self.seek_bar.isSliderDown() else self.idle_ms + 150
        if self.idle_ms < HIDE_CONTROLS_MS and self.isActiveWindow() | self.controls.isActiveWindow():
            if not self.controls.isVisible():
                self.controls.show()
                self._place_controls()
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
        self.offer_timer.stop()
        try:
            self.recorder.close()
            self.db.set_setting("volume", self.volume_bar.value())
        except sqlite3.Error as error:
            print(f"Position not saved: {error}")

    def closeEvent(self, event):
        self.finish()
        self.player.shut_down()
        event.accept()
