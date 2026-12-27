"""The real window with a small made-up library of generated clips."""
import os
import shutil
import time

import pytest
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from lastframe.app import build_window
from lastframe.db import Database
from lastframe.player.mpv_player import mpv
from lastframe.ui.library import Clickable


def wait(ms):
    # Not QTest.qWait: it holds Python's lock, so background threads would never run
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        wait(50)
    return False


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    out = tmp_path_factory.mktemp("clip") / "clip.mkv"
    m = mpv.MPV(o=str(out), ovc="libx264", ovcopts="preset=ultrafast", of="matroska", config=False)
    m.play("av://lavfi:testsrc=size=320x180:rate=10:duration=120")
    m.wait_for_playback()
    m.terminate()
    return out


@pytest.fixture
def app(tmp_path, clip):
    qt = QApplication.instance() or QApplication([])
    root = tmp_path / "It's [my] library"
    for name in ("Harbour.Lights.2024.1080p.mkv", "Night Signal S01\\S01E01-The Door.mkv",
                 "Night Signal S01\\S01E02-The Lamp.mkv"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(clip, root / name)
    db = Database(str(tmp_path / "t.db"))
    db.set_setting("root", str(root))
    w = build_window(db, str(tmp_path / "data"), vlc_file=str(tmp_path / "none.ini"), ao="null")
    w.show()
    w.activateWindow()
    assert until(lambda: "Harbour Lights (2024)" in texts(w))
    w.root = root
    yield w
    w.close()
    w.service.stop()
    qt.processEvents()
    db.close()


def texts(w):
    return [l.text().lstrip("▸▾ ") for l in w.library.scroll.widget().findChildren(QLabel)]


def click(w, text):
    for row in w.library.scroll.widget().findChildren(Clickable):
        if any(text in l.text() for l in row.findChildren(QLabel)):
            QTest.mouseClick(row, Qt.MouseButton.LeftButton)
            return
    raise AssertionError(f"{text!r} not in {texts(w)}")


def test_play_stop_and_continue(app):
    assert "Continue watching" not in texts(app)
    click(app, "Harbour Lights")
    assert until(lambda: app.recorder.ready)
    app.seek(60)
    wait(700)
    app.back()    # not the Esc key: windows of parallel test runs take focus from each other
    assert app.pages.currentWidget() is app.library
    assert "Continue watching" in texts(app)
    row = app.db.video(str(app.root / "Harbour.Lights.2024.1080p.mkv"))
    assert abs(row["position"] - 60.5) < 1.5
    assert until(lambda: app.service.still(row)), "no still was made"
    click(app, "Harbour Lights")    # the card, now at the top
    assert until(lambda: app.recorder.ready)
    assert abs(app.player.mpv.time_pos - row["position"]) < 1


def test_series_open_and_search(app):
    assert "S01E01   The Door" not in texts(app)
    click(app, "Night Signal")
    assert "S01E01   The Door" in texts(app)
    click(app, "Night Signal")
    app.library.search.setFocus()
    QTest.keyClicks(app.library.search, "lamp f m")
    assert app.library.search.text() == "lamp f m"    # not fullscreen, mute or pause
    assert not app.isFullScreen() and not app.player.mpv.mute
    app.library.search.setText("lamp")
    assert "S01E02   The Lamp" in texts(app) and "S01E01   The Door" not in texts(app)
    app.library.search.setText("zzz")
    assert texts(app) == ["Nothing matches your search."]


def test_file_changes_appear_without_a_restart(app, clip):
    shutil.copy(clip, app.root / "Winter.Map.2023.mkv")
    assert until(lambda: "Winter Map (2023)" in texts(app))
    old = app.root / "Night Signal S01"
    os.rename(old, app.root / "Night Signal Season 1")    # the watch must not lock folders
    os.remove(app.root / "Winter.Map.2023.mkv")
    assert until(lambda: "Winter Map (2023)" not in texts(app))
    assert "Night Signal" in texts(app)


def test_open_file_button_plays_the_chosen_file(app, monkeypatch):
    film = str(app.root / "Harbour.Lights.2024.1080p.mkv")
    monkeypatch.setattr("lastframe.player.window.QFileDialog.getOpenFileName", lambda *a: (film, ""))
    app.library.open_button.click()
    assert until(lambda: app.recorder.path == film and app.recorder.ready)


def test_settings_button_opens_the_settings(app, monkeypatch):
    shown = []
    monkeypatch.setattr("lastframe.ui.library.SettingsDialog.exec", lambda self: shown.append(self))
    app.library.settings_button.click()
    assert shown


def test_no_button_fails_silently(app, monkeypatch, capfd):
    """Errors in a click only go to stderr, which the packaged app does not have."""
    from PySide6.QtWidgets import QPushButton
    from lastframe.ui.settings import SettingsDialog
    film = str(app.root / "Harbour.Lights.2024.1080p.mkv")
    monkeypatch.setattr("lastframe.player.window.QFileDialog.getOpenFileName", lambda *a: ("", ""))
    monkeypatch.setattr("lastframe.ui.library.QFileDialog.getExistingDirectory", lambda *a: "")
    monkeypatch.setattr("lastframe.ui.library.SettingsDialog.exec", lambda self: None)
    dialog = SettingsDialog(app.service, app.library.choose_folder, app)
    capfd.readouterr()
    dialog.change.click()
    dialog.percent.setValue(90)
    dialog.auto_next.click()
    app.library.open_button.click()
    app.library.settings_button.click()
    app.open(film)
    assert until(lambda: app.recorder.ready)
    app.offer("Test", "Yes", lambda: None, "No", 5)
    clicked = [b for b in app.controls.findChildren(QPushButton) if not b.menu()]
    clicked.remove(app.library_button)    # last, because it leaves the player
    for b in clicked + [app.full_button, app.mute_button]:    # these two back to how they were
        b.click()
        wait(150)
    for menu in (app.audio_menu, app.subtitle_menu):
        menu.aboutToShow.emit()
    app.library_button.click()
    wait(300)
    assert len(clicked) >= 6
    assert "Error" not in capfd.readouterr().err
