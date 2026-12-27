"""The registry code, in a key of its own instead of the real file types."""
import winreg

import pytest

from lastframe import openwith

TEST = r"Software\LastframeTest"


def tree(key=TEST):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            subs, values, _ = winreg.QueryInfoKey(k)
            names = [winreg.EnumKey(k, i) for i in range(subs)]
            found = {(key, *winreg.EnumValue(k, i)[:2]) for i in range(values)}
    except FileNotFoundError:
        return set()
    for n in names:
        found |= tree(rf"{key}\{n}")
    return found


def delete(key):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            names = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except FileNotFoundError:
        return
    for n in names:
        delete(rf"{key}\{n}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


@pytest.fixture
def others():
    """What another player has already registered."""
    delete(TEST)
    for key, name, value in ((rf"{TEST}\.mkv", "", "Other.mkv"), (rf"{TEST}\.mkv\OpenWithProgids", "Other.mkv", "")):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    yield tree()
    delete(TEST)


def test_on_and_off_leaves_other_players_alone(others):
    assert not openwith.is_on(TEST)
    openwith.turn_on(r"C:\My Apps\Lastframe.exe", TEST)
    assert openwith.is_on(TEST) and others < tree()
    assert (rf"{TEST}\Lastframe.Video\shell\open\command", "", r'"C:\My Apps\Lastframe.exe" "%1"') in tree()
    openwith.turn_off(TEST)
    openwith.turn_off(TEST)    # twice is fine
    assert not openwith.is_on(TEST) and tree() == others


def test_a_moved_app_is_followed(others):
    openwith.follow_move(r"C:\new\Lastframe.exe", TEST)
    assert tree() == others    # off stays off
    openwith.turn_on(r"C:\old\Lastframe.exe", TEST)
    openwith.follow_move(r"C:\new\Lastframe.exe", TEST)
    assert not any("old" in str(v) for v in tree())
