"""The built app, dist/Lastframe/Lastframe.exe. Skipped when it is not built."""
import ctypes
import os
import sqlite3
import subprocess
import time
from ctypes import wintypes

import pytest

from test_player import clip  # noqa: F401  (fixture)

EXE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "dist", "Lastframe", "Lastframe.exe"))
pytestmark = pytest.mark.skipif(not os.path.exists(EXE), reason="not built")
user32 = ctypes.WinDLL("user32")


def windows(pid):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            text = ctypes.create_unicode_buffer(300)
            user32.GetWindowTextW(wintypes.HWND(hwnd), text, 300)
            found.append((hwnd, text.value))
        return True
    user32.EnumWindows(each, 0)
    return found


def until(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(0.1)
    return None


def titled(p, text):
    return next((h for h, t in windows(p.pid) if text in t), None)


def rows(data):
    con = sqlite3.connect(data / "lastframe.db")
    try:
        return dict(con.execute("SELECT path, position FROM videos").fetchall())
    finally:
        con.close()


def test_plays_takes_a_second_video_and_closes_cleanly(tmp_path, clip):
    other = tmp_path / "Second (2020) é.mkv"
    other.write_bytes(open(clip, "rb").read())
    data = tmp_path / "data"
    # No Python and no mpv on the PATH: everything must come from the package
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "QT_"))}
    env["PATH"] = r"C:\Windows\System32;C:\Windows"

    def start(*args):
        return subprocess.Popen([EXE, *args, "--data", str(data)], env=env, cwd=tmp_path)

    first = start(clip)
    try:
        assert until(lambda: titled(first, os.path.basename(clip)))
        time.sleep(3)
        second = start(other.name)    # a relative path, from another process
        assert second.wait(20) == 0
        window = until(lambda: titled(first, "Second (2020)"))
        assert window, windows(first.pid)
        time.sleep(3)
        user32.PostMessageW(wintypes.HWND(window), 0x0010, 0, 0)    # WM_CLOSE
        assert first.wait(20) == 0
    finally:
        first.kill()
    saved = rows(data)
    assert saved[str(clip)] > 0.5 and saved[str(other)] > 0.5
