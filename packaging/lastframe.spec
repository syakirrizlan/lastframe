# Build with build.cmd. Result: dist\Lastframe\Lastframe.exe
import os

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = os.path.dirname(SPECPATH)
VERSION = "1.0.0"
numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "Lastframe"), StringStruct("ProductName", "Lastframe"),
            StringStruct("FileVersion", VERSION), StringStruct("ProductVersion", VERSION),
            StringStruct("OriginalFilename", "Lastframe.exe")])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ])

a = Analysis(
    [os.path.join(SPECPATH, "start.py")],
    pathex=[os.path.join(ROOT, "src")],
    datas=[
        (os.path.join(ROOT, "assets"), "assets"),
        (os.path.join(ROOT, "vendor", "mpv"), os.path.join("vendor", "mpv")),
    ],
    excludes=["tkinter", "pytest", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="Lastframe", console=False, upx=False,
    icon=os.path.join(ROOT, "assets", "lastframe.ico"), version=version,
)
COLLECT(exe, a.binaries, a.datas, name="Lastframe", upx=False)
