"""File paths, including ones longer than Windows' normal 260-character limit."""
import os
import sys


def normal(path):
    """Absolute path without the \\\\?\\ prefix. Used for storing, showing and mpv."""
    path = os.fspath(path)
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    return os.path.abspath(path)


def extended(path):
    """Form to pass to Python's file functions, so long paths work."""
    path = normal(path)
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def same(a, b):
    return os.path.normcase(normal(a)) == os.path.normcase(normal(b))


def data_dir():
    return os.path.join(os.environ["LOCALAPPDATA"], "Lastframe")


def resource(*parts):
    """A file that comes with the app: from the package, or from the source folder."""
    source = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    return os.path.join(getattr(sys, "_MEIPASS", source), *parts)


def mpv_dir():
    return resource("vendor", "mpv")
