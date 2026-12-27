"""Stage 4 in the real window: tracks, subtitles, next episode, finished videos."""
import shutil

import pytest
from PySide6.QtWidgets import QApplication

from lastframe.db import Database
from lastframe.player import window as window_module
from lastframe.player.mpv_player import mpv
from lastframe.ui.settings import SettingsDialog
from test_library_screen import app, clip, click, texts, until, wait  # noqa: F401  (fixtures)

SRT = "1\n00:00:00,000 --> 00:01:50,000\n{}\n"


def open_(w, path):
    w.open(str(path))
    assert until(lambda: w.recorder.ready)


def names(menu):
    return [a.text() for a in menu.actions() if a.text()]


def pick(w, menu, text):
    menu.aboutToShow.emit()
    next(a for a in menu.actions() if text in a.text()).trigger()
    wait(300)


def episode(w, n):
    return w.root / "Night Signal S01" / f"S01E0{n}-The {'Door' if n == 1 else 'Lamp'}.mkv"


def test_subtitles_are_chosen_and_remembered_for_the_series(app):
    folder = app.root / "Night Signal S01"
    for n, stem in ((1, "S01E01-The Door"), (2, "S01E02-The Lamp")):
        for language in ("2_English", "3_French"):
            f = folder / "Subs" / stem / f"{language}.srt"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(SRT.format(f"{language} {n}"), "utf-8")
    open_(app, episode(app, 1))
    app.subtitle_menu.aboutToShow.emit()
    assert names(app.subtitle_menu) == ["Off", "2_English.srt", "3_French.srt", "Load a file..."]
    pick(app, app.subtitle_menu, "French")
    assert until(lambda: app.player.mpv.sub_text == "3_French 1")
    open_(app, episode(app, 2))
    assert until(lambda: app.player.mpv.sub_text == "3_French 2")
    pick(app, app.subtitle_menu, "Off")
    open_(app, episode(app, 1))
    wait(500)
    assert not app.player.mpv.sub_text


def test_subtitles_beside_the_video_show_by_themselves(app):
    (app.root / "Harbour.Lights.2024.1080p.srt").write_text(SRT.format("hello"), "utf-8")
    open_(app, app.root / "Harbour.Lights.2024.1080p.mkv")
    assert until(lambda: app.player.mpv.sub_text == "hello")


def test_audio_choice_carries_over_to_the_next_episode(app, tmp_path):
    parts = []
    for language, tone in (("jpn", 300), ("eng", 600)):
        out = tmp_path / f"{language}.mka"
        m = mpv.MPV(o=str(out), oac="aac", of="matroska", config=False, vid="no")
        m.play(f"av://lavfi:sine=frequency={tone}:duration=110")
        m.wait_for_playback()
        m.terminate()
        parts.append((language, str(out)))

    def add_audio():
        app.player.mpv.command("audio-add", parts[0][1], "auto", "", "jpn")
        app.player.mpv.command("audio-add", parts[1][1], "auto", "", "eng")
    open_(app, episode(app, 1))
    add_audio()
    app.audio_menu.aboutToShow.emit()
    assert len(names(app.audio_menu)) == 2
    pick(app, app.audio_menu, "eng.mka")
    assert next(t for t in app.player.tracks("audio") if t["selected"])["lang"] == "eng"
    open_(app, episode(app, 2))
    add_audio()
    app._apply_choices()
    assert until(lambda: any(t["selected"] and t["lang"] == "eng" for t in app.player.tracks("audio")))


def test_next_episode_counts_down_and_plays(app, monkeypatch):
    monkeypatch.setattr(window_module, "NEXT_EPISODE_SECONDS", 2)
    open_(app, episode(app, 1))
    app.seek(119)
    assert until(lambda: not app.offer_bar.isHidden())
    assert app.offer_label.text() == "Next: S01E02  The Lamp in 2"
    assert app.db.video(str(episode(app, 1)))["finished"]
    assert until(lambda: app.recorder.path == str(episode(app, 2)) and app.recorder.ready, 6)
    assert app.offer_bar.isHidden() and app.player.mpv.time_pos < 3 and not app.player.mpv.pause
    app.seek(119)    # the last episode offers nothing
    assert until(lambda: app.player.at_end)
    wait(500)
    assert app.offer_bar.isHidden()


def test_next_episode_can_be_cancelled_or_only_offered(app, monkeypatch):
    monkeypatch.setattr(window_module, "NEXT_EPISODE_SECONDS", 1)
    open_(app, episode(app, 1))
    app.seek(119)
    assert until(lambda: not app.offer_bar.isHidden())
    app.offer_no.click()
    wait(1600)
    assert app.recorder.path == str(episode(app, 1))
    app.db.set_setting("auto_next", 0)
    app.seek(110)
    wait(300)
    app.seek(119)
    assert until(lambda: not app.offer_bar.isHidden())
    wait(1600)
    assert app.recorder.path == str(episode(app, 1)) and app.offer_label.text() == "Next: S01E02  The Lamp"
    app.offer_yes.click()
    assert until(lambda: app.recorder.path == str(episode(app, 2)))


def test_a_finished_video_starts_over_but_offers_the_old_place(app):
    film = app.root / "Harbour.Lights.2024.1080p.mkv"
    open_(app, film)
    app.seek(115)
    wait(400)
    app.back()
    stopped = app.db.video(str(film))["position"]
    open_(app, film)
    assert app.player.mpv.time_pos < 2
    assert app.offer_yes.text().startswith("Resume at 0:01:5")
    app.back()    # looking at the start must not lose the old time
    assert app.db.video(str(film))["position"] == stopped
    open_(app, film)
    app.offer_yes.click()
    wait(500)
    assert abs(app.player.mpv.time_pos - stopped) < 2 and app.offer_bar.isHidden()


def test_marking_by_hand_keeps_the_time(app):
    film = str(app.root / "Harbour.Lights.2024.1080p.mkv")
    open_(app, film)
    app.seek(60)
    wait(400)
    app.back()
    position = app.db.video(film)["position"]
    [item] = app.service.view().movies
    next(a for a in app.library.menu(item).actions() if a.text() == "Mark as finished").trigger()
    assert "Finished" in texts(app) and "Continue watching" not in texts(app)
    [item] = app.service.view().movies
    next(a for a in app.library.menu(item).actions() if a.text() == "Mark as not finished").trigger()
    assert "Continue watching" in texts(app) and app.db.video(film)["position"] == position


def test_go_to_time_and_repeat(app):
    open_(app, app.root / "Harbour.Lights.2024.1080p.mkv")
    assert until(lambda: app.length)
    answers = iter([("9:99", True), ("5:00:00", True), ("1:10", True)])
    app.ask = lambda hint: next(answers)
    app.go_to_time()
    wait(400)
    assert abs(app.player.mpv.time_pos - 70) < 2
    app.repeat_action.setChecked(True)
    app.seek(119)
    assert until(lambda: app.player.mpv.time_pos is not None and app.player.mpv.time_pos < 5)
    assert app.offer_bar.isHidden()


def test_play_at_the_end_starts_again(app):
    open_(app, app.root / "Harbour.Lights.2024.1080p.mkv")
    app.seek(119)
    assert until(lambda: app.player.at_end)
    app.toggle_pause()
    wait(500)
    assert app.player.mpv.time_pos < 3 and not app.player.mpv.pause


def test_finished_percent_is_a_setting(app):
    dialog = SettingsDialog(app.service, lambda: None, app)
    dialog.percent.setValue(50)
    film = str(app.root / "Harbour.Lights.2024.1080p.mkv")
    open_(app, film)
    app.seek(65)
    wait(400)
    app.back()
    assert app.db.video(film)["finished"]
