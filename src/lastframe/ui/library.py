"""The library screen: Continue watching with stills, then series and movies as compact lines."""
import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from lastframe.timecode import clock
from lastframe.ui.settings import SettingsDialog

ASSETS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "assets"))
CONTINUE_LIMIT = 5
STILL = (142, 80)
STYLE = """
QLineEdit { background: #2A2A28; border: 1px solid #2A2A28; border-radius: 6px; padding: 7px 12px; }
QLineEdit:focus { border-color: #77756E; }
QScrollArea { border: 0; }
QLabel, QSvgWidget { background: transparent; }
QLabel#heading { font: 600 13pt 'Segoe UI'; padding: 18px 0 6px 0; }
QLabel#dim { color: #A5A39A; }
QLabel#still { background: #2A2A28; }
QFrame#line { border: 0; border-top: 1px solid #33322F; }
QFrame#line:hover, QFrame#card:hover { background: #242422; }
QFrame#line:focus, QFrame#card:focus { background: #2A2A28; }
QProgressBar { background: #44433F; border: 0; }
QProgressBar::chunk { background: #C8302A; }
QScrollBar:vertical { background: #181818; width: 12px; }
QScrollBar::handle:vertical { background: #44433F; border-radius: 4px; min-height: 40px; margin: 2px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
"""


def dim(text):
    label = text_label(text)
    label.setObjectName("dim")
    return label


def text_label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    # Long names are cut off instead of making the window wider
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    label.setMinimumWidth(40)
    return label


class Clickable(QFrame):
    """A line that opens with a click, Enter or Space."""
    clicked = Signal()

    def __init__(self, name):
        super().__init__()
        self.setObjectName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


def line(name, middle, right, indent=0):
    row = Clickable("line")
    row.setAccessibleName(f"{name}, {middle}, {right}")
    box = QHBoxLayout(row)
    box.setContentsMargins(4 + indent, 8, 4, 8)
    box.addWidget(text_label(name), 6)
    box.addWidget(dim(middle), 2)
    end = dim(right)
    end.setAlignment(Qt.AlignmentFlag.AlignRight)
    box.addWidget(end, 2)
    row.setToolTip(name)
    return row


class LibraryPage(QWidget):
    play = Signal(str)
    root_chosen = Signal(str)
    open_file = Signal()

    def __init__(self, service):
        super().__init__()
        self.setStyleSheet(STYLE)
        self.service = service
        self.open_series = set()
        self.show_all = False
        self.search = QLineEdit(placeholderText="Search", clearButtonEnabled=True)
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self._search_changed)
        self.open_button = QPushButton("Open file", clicked=self.open_file.emit)
        self.settings_button = QPushButton("Settings", clicked=self.show_settings)
        self.notice = dim("")
        logo = QSvgWidget(os.path.join(ASSETS, "lastframe-logo-for-dark-background.svg"))
        logo.setFixedSize(190, 30)

        top = QHBoxLayout()
        top.addWidget(logo)
        top.addSpacing(20)
        top.addWidget(self.notice, 1)
        top.addWidget(self.search)
        top.addWidget(self.open_button)
        top.addWidget(self.settings_button)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box = QVBoxLayout(self)
        box.setContentsMargins(36, 22, 24, 0)
        box.addLayout(top)
        box.addWidget(self.scroll, 1)

        # Several background results in a row redraw the list once
        self.redraw = QTimer(self, singleShot=True, interval=100, timeout=self.refresh)
        service.changed.connect(lambda: self.redraw.isActive() or self.redraw.start())
        service.unavailable.connect(lambda root: self.notice.setText(f"{root} is not available"))
        service.text_files_failed.connect(self.notice.setText)
        self.refresh()

    def show_settings(self):
        SettingsDialog(self.service, self.choose_folder, self).exec()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose your movie folder", self.service.root)
        if folder:
            self.root_chosen.emit(folder)
            self.notice.setText("Scanning...")

    def _search_changed(self):
        self.refresh()
        self.scroll.verticalScrollBar().setValue(0)

    def refresh(self):
        if self.service.stopping.is_set():
            return
        at = self.scroll.verticalScrollBar().value()
        view = self.service.view()
        words = self.search.text().casefold().split()
        body = QWidget()
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(0, 0, 14, 24)
        self.list.setSpacing(0)
        found = self._fill(view, words)
        if found:
            if self.notice.text() == "Scanning..." or self.notice.text().endswith("is not available"):
                self.notice.setText("")
        elif not self.service.root:
            self._message("Choose the folder that holds your movies and series.")
            self.list.addWidget(QPushButton("Choose folder", clicked=self.choose_folder), 0, Qt.AlignmentFlag.AlignLeft)
        else:
            self._message("Nothing matches your search." if words else "No videos found yet.")
        self.list.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().setValue(at)
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(at))

    def _fill(self, view, words):
        def matches(text):
            return all(w in text for w in words)

        count = 0
        if view.continuing and not words:
            self._heading("Continue watching")
            shown = view.continuing if self.show_all else view.continuing[:CONTINUE_LIMIT]
            for item in shown:
                self.list.addWidget(self._card(item))
            if len(view.continuing) > CONTINUE_LIMIT:
                text = "Show fewer" if self.show_all else f"Show all {len(view.continuing)}"
                self.list.addWidget(QPushButton(text, clicked=self._toggle_all), 0, Qt.AlignmentFlag.AlignLeft)
            count += len(shown)

        series = []
        for s in view.series:
            whole = matches(s.name.casefold())
            episodes = s.episodes if whole else [e for e in s.episodes if matches(e.search_text)]
            if episodes:
                series.append((s, episodes, s.name in self.open_series or (bool(words) and not whole)))
        if series:
            self._heading("Series")
            for s, episodes, is_open in series:
                self._series(s, episodes, is_open)
        movies = [m for m in view.movies if matches(m.search_text)]
        if movies:
            self._heading("Movies")
            for m in movies:
                self._video(m, m.title.label)
        extras = [x for x in view.extras if matches(x.search_text)]
        if extras:
            self._heading("Extras")
            name, is_open = "\0extras", "\0extras" in self.open_series or bool(words)
            row = line(("▾  " if is_open else "▸  ") + "Featurettes and behind the scenes", f"{len(extras)} videos", "")
            row.clicked.connect(lambda: self._toggle(name))
            self.list.addWidget(row)
            if is_open:
                for x in extras:
                    self._video(x, x.title.name, indent=28, middle=x.title.parent)
        return count + len(series) + len(movies) + len(extras)

    def _heading(self, text):
        label = QLabel(text)
        label.setObjectName("heading")
        self.list.addWidget(label)

    def _message(self, text):
        label = dim(text)
        label.setContentsMargins(0, 40, 0, 12)
        self.list.addWidget(label)

    def _video(self, item, name, indent=20, middle=""):
        if len(item.copies) > 1:
            middle = f"{len(item.copies)} copies"
        row = line(name, middle, item.state, indent)
        row.setToolTip(item.row["path"])
        row.clicked.connect(lambda: self.play.emit(item.row["path"]))
        self._add_menu(row, item)
        self.list.addWidget(row)

    def _series(self, s, episodes, is_open):
        following = s.next
        row = line(("▾  " if is_open else "▸  ") + s.name, f"{s.watched} of {len(s.episodes)} watched",
                   f"Next: {following.title.code}" if following else "All watched")
        row.clicked.connect(lambda: self._toggle(s.name))
        self.list.addWidget(row)
        if is_open:
            for e in episodes:
                self._video(e, f"{e.title.code}   {e.title.episode_title}".rstrip(), indent=28)

    def _card(self, item):
        r, t = item.row, item.title
        card = Clickable("card")
        picture = QLabel()
        picture.setObjectName("still")
        picture.setFixedSize(*STILL)
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        file = self.service.still(r)
        if file:
            image = QPixmap(file).scaled(
                *STILL, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            picture.setPixmap(image.copy((image.width() - STILL[0]) // 2, (image.height() - STILL[1]) // 2, *STILL))
        name = text_label(t.label)
        name.setStyleSheet("font-size: 12pt")
        about = f"{t.code}  {t.episode_title}".rstrip() if t.kind == "episode" else "Movie"
        if r["incomplete"]:
            about += ", incomplete download"
        position = ("about " if r["estimated"] else "") + clock(r["position"])
        time = dim(f"{position} of {clock(r['duration'])}" if r["duration"] else position)
        bar = QProgressBar(textVisible=False)
        bar.setFixedHeight(5)
        bar.setRange(0, 1000)
        bar.setValue(int(1000 * r["position"] / r["duration"]) if r["duration"] else 0)
        grid = QGridLayout(card)
        grid.setContentsMargins(0, 8, 4, 8)
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(4)
        grid.addWidget(picture, 0, 0, 2, 1)
        grid.addWidget(name, 0, 1, Qt.AlignmentFlag.AlignBottom)
        grid.addWidget(dim(about), 1, 1, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(time, 0, 2, Qt.AlignmentFlag.AlignBottom)
        grid.addWidget(bar, 1, 2, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(1, 5)
        grid.setColumnStretch(2, 3)
        card.setAccessibleName(f"Continue {t.label} {t.code} at {position}")
        card.clicked.connect(lambda: self.play.emit(r["path"]))
        self._add_menu(card, item)
        return card

    def _add_menu(self, widget, item):
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        widget.customContextMenuRequested.connect(lambda at: self.menu(item).exec(widget.mapToGlobal(at)))

    def menu(self, item):
        finished = bool(item.row["finished"])
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction("Play", lambda: self.play.emit(item.row["path"]))
        menu.addAction("Mark as not finished" if finished else "Mark as finished",
                       lambda: self.mark(item, not finished))
        return menu

    def mark(self, item, finished):
        """By hand. The stored time stays either way."""
        db = self.service.db
        (db.mark_finished if finished else db.mark_unfinished)(item.row["id"])
        self.refresh()

    def _toggle(self, name):
        self.open_series ^= {name}
        self.refresh()

    def _toggle_all(self):
        self.show_all = not self.show_all
        self.refresh()
