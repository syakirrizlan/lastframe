from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox,
)

from lastframe import openwith
from lastframe.db import FINISHED_PERCENT


class SettingsDialog(QDialog):
    """Changes apply at once."""

    def __init__(self, service, choose_folder, parent=None):
        super().__init__(parent)
        self.service = service
        self.setWindowTitle("Lastframe settings")
        db = service.db

        self.folder = QLabel(service.root or "Not chosen yet")
        self.change = QPushButton("Change", clicked=lambda: (choose_folder(), self.folder.setText(service.root or "Not chosen yet")))
        folder = QHBoxLayout()
        folder.addWidget(self.folder, 1)
        folder.addWidget(self.change)

        self.percent = QSpinBox(minimum=50, maximum=100, suffix=" %")
        self.percent.setValue(db.setting("finished_percent", FINISHED_PERCENT))
        self.percent.setToolTip("Used from now on. Videos already marked keep their mark.")
        self.percent.valueChanged.connect(lambda v: db.set_setting("finished_percent", v))

        self.auto_next = QCheckBox("Play the next episode after 10 seconds")
        self.auto_next.setChecked(bool(db.setting("auto_next", 1)))
        self.auto_next.toggled.connect(lambda on: db.set_setting("auto_next", int(on)))

        self.text_files = QCheckBox("Write watch-progress.txt and watch-list.txt")
        self.text_files.setChecked(service.text_files)
        self.text_files.clicked.connect(self._text_files_clicked)

        self.open_with = QCheckBox('Show Lastframe in "Open with" for .mkv and .mp4')
        self.open_with.setToolTip("Your default player does not change.")
        self.open_with.setChecked(openwith.is_on())
        self.open_with.clicked.connect(lambda on: openwith.turn_on() if on else openwith.turn_off())

        form = QFormLayout(self)
        form.setContentsMargins(20, 20, 20, 16)
        form.setVerticalSpacing(14)
        form.addRow("Movie folder", folder)
        form.addRow("Finished at", self.percent)
        form.addRow("Episodes", self.auto_next)
        form.addRow("Tracker files", self.text_files)
        if openwith.available:
            form.addRow("Windows", self.open_with)
        form.addRow(QDialogButtonBox(QDialogButtonBox.StandardButton.Close, rejected=self.reject))
        self.setMinimumWidth(480)

    def _text_files_clicked(self, on):
        if on and not self.confirm(
                "Let Lastframe write in your movie folder?\n\n"
                "After each video it adds one line to watch-progress.txt next to that video, and updates "
                "watch-list.txt. Your existing lines are kept. Videos and subtitles are never changed."):
            self.text_files.setChecked(False)
            return
        self.service.set_text_files(on)

    def confirm(self, question):
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(self, "Lastframe", question, yes | no, no) == yes
