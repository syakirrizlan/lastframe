import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lastframe.db import Database
from lastframe.player.window import PlayerWindow


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    db = Database(str(tmp_path / "t.db"))
    windows = []

    def make():
        w = PlayerWindow(db, ao="null")
        w.show()
        w.activateWindow()
        QTest.qWaitForWindowActive(w)
        windows.append(w)
        return w
    yield make
    for w in windows:
        w.close()
        w.deleteLater()
    app.processEvents()
    db.close()


def test_volume_is_remembered(window):
    w = window()
    assert w.player.mpv.volume == 100
    w.volume_bar.setValue(40)
    assert w.player.mpv.volume == 40
    w.close()
    again = window()
    assert again.player.mpv.volume == 40
    assert again.volume_label.text() == "40%"


def test_keys_change_and_limit_volume(window):
    w = window()
    QTest.keyClick(w, Qt.Key.Key_Up)
    assert w.player.mpv.volume == 100
    QTest.keyClick(w, Qt.Key.Key_Down)
    assert w.player.mpv.volume == 95


def test_mute_keeps_the_volume_and_changing_it_unmutes(window):
    w = window()
    w.volume_bar.setValue(60)
    QTest.keyClick(w, Qt.Key.Key_M)
    assert w.player.mpv.mute and w.volume_label.text() == "Muted"
    QTest.keyClick(w, Qt.Key.Key_M)
    assert not w.player.mpv.mute and w.player.mpv.volume == 60
    QTest.keyClick(w, Qt.Key.Key_M)
    QTest.keyClick(w, Qt.Key.Key_Down)
    assert not w.player.mpv.mute and w.player.mpv.volume == 55
