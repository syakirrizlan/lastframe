import pytest

from lastframe.player import tracks
from lastframe.timecode import clock, parse_time


@pytest.mark.parametrize("text, want", {
    "1:02:30": 3750, "45:10": 2710, "90": 5400, "0:00:10": 10, " 2:00 ": 120, "90:00": 5400,
    "": None, "abc": None, "1:75": None, "1:75:00": None, "1:2:3:4": None, "-5": None, "1.5": None}.items())
def test_parse_time(text, want):
    assert parse_time(text) == want
    if want is not None:
        assert parse_time(clock(want)) == want


def make(root, *names):
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


def found(root, video):
    return [str(f)[len(str(root)) + 1:] for f in tracks.subtitle_files(str(root / video))]


def test_subtitles_of_a_movie_alone_in_its_folder(tmp_path):
    make(tmp_path, "Film [x].mp4", "Film [x].srt", "Other name.srt", "Subs/eng.srt", "Subs/fre.srt", "notes.txt")
    assert found(tmp_path, "Film [x].mp4") == ["Film [x].srt", "Other name.srt", "Subs\\eng.srt", "Subs\\fre.srt"]


def test_subtitles_of_an_episode_do_not_mix(tmp_path):
    make(tmp_path, "S.S01E01.mp4", "S.S01E02.mp4", "S.S01E01.en.srt", "S.S01E02.srt",
         "Subs/S.S01E01/2_English.srt", "Subs/S.S01E02/2_English.srt", "Subs/S.S01E02.fre.srt")
    assert found(tmp_path, "S.S01E01.mp4") == ["S.S01E01.en.srt", "Subs\\S.S01E01\\2_English.srt"]
    assert found(tmp_path, "S.S01E02.mp4") == ["S.S01E02.srt", "Subs\\S.S01E02.fre.srt", "Subs\\S.S01E02\\2_English.srt"]


def test_a_series_shares_its_choice_and_movies_do_not():
    a = tracks.scope("D:\\M\\Show S01 1080p\\S01E01-The Door.mkv")
    assert a == tracks.scope("D:\\M\\Show S01 1080p\\watched\\S01E02-The Lamp.mkv")
    assert tracks.scope("D:\\M\\Film.2020.mkv") != tracks.scope("D:\\M\\Film.2021.mkv")


def test_the_same_track_is_found_in_the_next_episode():
    first = [{"id": 1, "lang": "jpn"}, {"id": 2, "lang": "eng"}, {"id": 3, "lang": "eng", "title": "Commentary"}]
    other_order = [{"id": 1, "lang": "eng", "title": "Commentary"}, {"id": 2, "lang": "eng"}, {"id": 3, "lang": "jpn"}]
    for t, want in ((first[0], 3), (first[1], 2), (first[2], 1)):
        assert tracks.find(other_order, tracks.remember(t))["id"] == want
    assert tracks.find([{"id": 1, "lang": "fre"}], tracks.remember(first[0])) is None
    outside = {"id": 4, "external-filename": "D:/M/Subs/a/2_English.srt"}
    assert tracks.find([outside], tracks.remember(outside)) is outside
