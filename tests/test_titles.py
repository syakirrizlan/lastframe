import pytest

from lastframe.library.titles import is_watched_folder, parse

EPISODES = {
    "Night Signal S01 1080p Dual Audio WEBRip DD+ x265-GRP\\S01E04-The Mirror [1A2B3C4D].mkv": ("Night Signal", 1, 4, "The Mirror"),
    "Night Signal S01 1080p WEBRip x265-GRP\\watched\\S01E01-The Door [5E6F7A8B].mkv": ("Night Signal", 1, 1, "The Door"),
    "Umi - Umi no Uta S01 1080p WEBRip AAC x265-GRP\\[GRP] Umi - Umi no Uta - 17.mkv": ("Umi - Umi no Uta", 1, 17, ""),
    "[Subs] Salt Witch (01-08) (480p) [Batch]\\watched\\[Subs] Salt Witch - 05v3 (480p) [9C0D1E2F].mkv": ("Salt Witch", 1, 5, ""),
    "Iron Show S02\\watched\\Iron.Show.(2021).S02E03.One.Letter,.One.Lamp!.1080p.10bit.WEB-DL.mkv": ("Iron Show", 2, 3, "One Letter, One Lamp!"),
    "Iron\\Iron Show (2021) - S01E01 - It's Raining Again (1080p WEB-DL x265).mkv": ("Iron Show", 1, 1, "It's Raining Again"),
    "Iron.Show.2019.S01E02.Marble.AMZN.WEB-DL.DDP5.1.H.264-GRP.mkv": ("Iron Show", 1, 2, "Marble"),
    "Iron Show Season 2\\Iron Show S02e02 Proper Tea And Toast.mkv": ("Iron Show", 2, 2, "Proper Tea And Toast"),
    "A S01\\Person.of.Note.S01E01.1080p.BluRay.x265-GRP.mp4": ("Person of Note", 1, 1, ""),
}
MOVIES = {
    "Spider Web (2024) [1080p] [WEBRip] [x265]\\Spider.Web.2024.1080p.WEBRip.x265.10bit.AAC5.1-[GRP].mp4": "Spider Web (2024)",
    "Orbit.2015.EXTENDED.1080p.BluRay.DDP5.1.x265\\Orbit.2015.EXTENDED.1080p.BluRay.DDP5.1.x265.mkv": "Orbit (2015)",
    "Runner 2049 (2017).mkv": "Runner 2049 (2017)",
    "Cats.and.Dogs.2024.1080p.HDTS.H.264-GRP\\cats.and.dogs.2024.1080p.hdts.h.264-grp.mkv": "Cats and Dogs (2024)",
    "www.Example.org    -    Travellers 2016 REPACK 1080p BluRay\\Travellers 2016 REPACK 1080p BluRay x265.mkv": "Travellers (2016)",
    "la torre\\La torre - The Tower (2017) 1080p h264 Ac3 5.1 Ita Eng.mkv": "La torre - The Tower (2017)",
    "Holiday.mp4": "Holiday",
    "Holiday 4K.mp4": "Holiday",
}


@pytest.mark.parametrize("path, want", EPISODES.items())
def test_episodes(path, want):
    t = parse(path)
    assert (t.kind, t.name, t.season, t.episode, t.episode_title) == ("episode", *want)


@pytest.mark.parametrize("path, want", MOVIES.items())
def test_movies(path, want):
    t = parse(path)
    assert (t.kind, t.label) == ("movie", want)


def test_extras_belong_to_their_movie():
    t = parse("Glass (2026) (1080p BluRay)\\Featurettes\\The Cast of “Glass” Read Each Other's Lines.mkv")
    assert (t.kind, t.name, t.parent) == ("extra", "The Cast of “Glass” Read Each Other's Lines", "Glass (2026)")


def test_watched_folders():
    assert is_watched_folder("watched") and is_watched_folder("0.watched already") and is_watched_folder("Watched")
    assert not is_watched_folder("The Watched (2024)") and not is_watched_folder("Unwatched")
