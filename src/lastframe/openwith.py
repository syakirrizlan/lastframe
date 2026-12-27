"""Lastframe in the "Open with" list of Windows, for this user only.

It only adds an entry. The default player stays what it is."""
import ctypes
import sys
import winreg

CLASSES = r"Software\Classes"
PROG_ID = "Lastframe.Video"
TYPES = (".mkv", ".mp4")

available = bool(getattr(sys, "frozen", False))    # only the packaged app has an .exe to offer


def _command(exe):
    return f'"{exe}" "%1"'


def _value(key, name=""):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def is_on(classes=CLASSES):
    return _value(rf"{classes}\{PROG_ID}\shell\open\command") is not None


def turn_on(exe=sys.executable, classes=CLASSES):
    base = rf"{classes}\{PROG_ID}"
    for key, name, value in (
        (base, "", "Video"),
        (rf"{base}\DefaultIcon", "", f'"{exe}",0'),
        (rf"{base}\shell\open", "FriendlyAppName", "Lastframe"),
        (rf"{base}\shell\open\command", "", _command(exe)),
        *((rf"{classes}\{t}\OpenWithProgids", PROG_ID, "") for t in TYPES),
    ):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    _tell_windows()


def turn_off(classes=CLASSES):
    for t in TYPES:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{classes}\{t}\OpenWithProgids", 0,
                                winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, PROG_ID)
        except FileNotFoundError:
            pass
    base = rf"{classes}\{PROG_ID}"
    for key in (rf"{base}\shell\open\command", rf"{base}\shell\open", rf"{base}\shell", rf"{base}\DefaultIcon", base):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass
    _tell_windows()


def follow_move(exe=sys.executable, classes=CLASSES):
    """The app's folder may have been moved since the entry was made."""
    if is_on(classes) and _value(rf"{classes}\{PROG_ID}\shell\open\command") != _command(exe):
        turn_on(exe, classes)


def _tell_windows():
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)    # SHCNE_ASSOCCHANGED
