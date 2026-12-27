"""Reading the library folder. Nothing here writes to it."""
import os
from dataclasses import dataclass, field

from lastframe import paths
from lastframe.textfiles import progress

VIDEO_TYPES = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm")
SAMPLES = 12


@dataclass(frozen=True)
class File:
    path: str
    size: int
    mtime: float


@dataclass
class Result:
    root: str
    files: list = field(default_factory=list)
    progress: list = field(default_factory=list)    # (folder, [Entry])


def scan(root):
    """Everything below root, or None when the folder is unavailable, such as an unplugged drive."""
    result = Result(paths.normal(root))
    folders = [paths.extended(root)]
    try:
        os.scandir(folders[0]).close()
    except OSError:
        return None
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    if e.is_dir(follow_symlinks=False):
                        folders.append(e.path)
                    elif e.name.lower().endswith(VIDEO_TYPES):
                        info = e.stat()
                        result.files.append(File(paths.normal(e.path), info.st_size, info.st_mtime))
                    elif e.name.lower() == progress.FILE_NAME:
                        with open(e.path, encoding="utf-8-sig", errors="replace") as f:
                            result.progress.append((paths.normal(folder), progress.parse(f.read())))
        except OSError:
            continue    # e.g. deleted during the scan, or locked; the next scan gets it
    return result


def looks_incomplete(path, size):
    """True when much of the file is empty, as in an unfinished torrent."""
    empty = 0
    with open(paths.extended(path), "rb", buffering=0) as f:
        for i in range(SAMPLES):
            f.seek(size * i // SAMPLES)
            empty += not any(f.read(4096))
    return empty >= 3
