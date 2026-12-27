"""Turn file and folder names into titles. Pure text work: nothing here touches the disk."""
import re
from dataclasses import dataclass

EXTRAS = {"featurettes", "extras", "extra", "bonus", "behind the scenes", "deleted scenes", "interviews",
          "trailers", "trailer", "samples", "sample", "shorts", "scenes"}
# The first of these ends the title; everything after it describes the release
TAGS = re.compile(
    r"\b(\d{3,4}p|web-?(dl|rip)|blu-?ray|b[rd]rip|hdrip|hdcam|hdts|hdtv|dvdrip|remux|amzn|dsnp|"
    r"x26[45]|h ?26[45]|hevc|10bit|dual[ -]audio|ddp?5|aac|ac3|eac3)\b", re.I)
# Real titles use these words too, so they only count at the very end or right before a tag
WEAK = re.compile(r"(\s+(4k|uhd|repack|proper|extended|unrated|complete|multi|hdr|hq|nf|cr))+\s*$", re.I)
YEAR = re.compile(r"^(.+)[\s(\[]+((?:19|20)\d\d)(?![\dp])")
SXXEXX = re.compile(r"^(.*?)\bS(\d{1,2})[ .]?E(\d{1,3})(?:v\d)?\b(.*)$", re.I)
NUMBERED = re.compile(r"^(.+?) - (\d{2,3})(?:v\d)?(?=\s|$|\[|\()(.*)$")
SERIES_FOLDER = re.compile(r"\bS\d{1,2}\b|\bseason\b|\(\d+-\d+\)", re.I)
SEASON = re.compile(r"\bS(?:eason\s*)?(\d{1,2})\b", re.I)


@dataclass(frozen=True)
class Title:
    kind: str                    # "movie", "episode" or "extra"
    name: str                    # movie title, series name, or the extra's own name
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_title: str = ""
    parent: str = ""             # for an extra: what it belongs to

    @property
    def label(self):
        return f"{self.name} ({self.year})" if self.year else self.name

    @property
    def code(self):
        return f"S{self.season:02}E{self.episode:02}" if self.kind == "episode" else ""


def is_watched_folder(name):
    return re.fullmatch(r"[\d.\s_-]*watched(\s+already)?", name, re.I) is not None


def key(text):
    """For comparing names: letters and digits only."""
    return "".join(c for c in text.casefold() if c.isalnum())


def _spaced(text):
    # Dots and underscores separate words only when the name has no real spaces
    text = re.sub(r"_+", " ", text) if " " in text else re.sub(r"[._]+", " ", text)
    text = re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", text)               # [Group]
    text = re.sub(r"^\s*www\.\S+\s+-\s+", "", text, flags=re.I)    # site adverts
    return re.sub(r"\s+", " ", text).strip()


def _trim(text):
    text = re.sub(r"\[[^\]]*\]?", " ", text)
    text = re.sub(r"\(\s*\)?\s*$", "", text)
    return re.sub(r"\s+", " ", text).strip(" -.,(")


def _before_tags(text):
    m = TAGS.search(text)
    return WEAK.sub("", text[:m.start()] if m and m.start() else text)


def _without_year(text):
    return _trim(re.sub(r"[\s(\[]+(?:19|20)\d\d[)\]]?\s*(-\s*)?$", "", text.rstrip(" -")))


def _series_from_folder(name):
    name = _spaced(name)
    m = SERIES_FOLDER.search(name)
    return _without_year(_before_tags(name[:m.start()] if m and m.start() else name))


def _movie(name):
    name = _before_tags(name)
    m = YEAR.match(name)
    return (_trim(m[1]), int(m[2])) if m else (_trim(name), None)


def parse(relative_path):
    """`relative_path` is the path below the library root."""
    *folders, file = re.split(r"[\\/]", relative_path)
    base = _spaced(re.sub(r"\.[^.]+$", "", file))
    folders = [f for f in folders if not is_watched_folder(f)]

    for i, folder in enumerate(folders):
        if folder.strip().casefold() in EXTRAS:
            parent = parse("\\".join([*folders[:i], folders[i - 1] + ".x"])).label if i else ""
            return Title("extra", _trim(base), parent=parent)

    folder = folders[-1] if folders else ""
    m = SXXEXX.match(base)
    if m:
        series = _without_year(m[1]) or next((s for s in map(_series_from_folder, reversed(folders)) if s), "Unknown series")
        return Title("episode", series, None, int(m[2]), int(m[3]), _trim(_before_tags(" " + m[4].lstrip(" -.")).strip()))
    m = NUMBERED.match(base)
    if m and (file.startswith("[") or SERIES_FOLDER.search(folder)):
        season = SEASON.search(_spaced(folder))
        return Title("episode", _trim(m[1]), None, int(season[1]) if season else 1, int(m[2]),
                     _trim(_before_tags(" " + m[3]).strip()))

    name, year = _movie(base)
    if folder and name == name.lower():
        better, folder_year = _movie(_spaced(folder))
        if key(better) == key(name):
            name, year = better, year or folder_year
    return Title("movie", name or base, year)
