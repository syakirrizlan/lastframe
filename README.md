# Lastframe

A movie player for Windows that remembers exactly where you stopped.

- Resumes every video at the exact position, even after a crash.
- Shows your movies and series as a list, with Continue watching at the top.
- Remembers audio and subtitle choices for each series and movie.
- Offers the next episode, with a 10-second countdown.
- Works offline: no account, no tracking, no uploads.

It never changes, moves or deletes videos or subtitles.

## Use it

Open `Lastframe.exe` and choose your movie folder. Keep `Lastframe.exe` and the `_internal` folder beside it together. To have it at hand, right-click `Lastframe.exe` and choose **Pin to Start**.

| Key | Action |
|---|---|
| Space | Play or pause |
| Left, Right | Back or forward 10 seconds |
| Up, Down | Volume |
| M | Mute |
| F | Fullscreen |
| Ctrl+T | Go to a time |
| Ctrl+O | Open a file |
| Esc | Leave fullscreen, or go back to the library |

Right-click a video in the library to mark it as finished or not finished.

In **Settings**:

- **Finished at**: how far a video must be watched to count as finished.
- **Tracker files**: off by default. Writes `watch-progress.txt` beside each video and `watch-list.txt` in the movie folder.
- **Windows**: off by default. Adds Lastframe to "Open with" for `.mkv` and `.mp4`. Your default player does not change.

## Remove it

1. If you turned on "Open with", turn it off in Settings.
2. Close Lastframe and delete its folder.
3. To also delete your watch history, delete `%LOCALAPPDATA%\Lastframe`.

Your videos, subtitles and tracker text files stay as they are.

## Build it

You need Windows 11 and Python 3.11.

1. `python -m venv .venv`
2. `.venv\Scripts\pip install -r requirements.txt`
3. Download the libmpv archive named in [vendor/mpv/SOURCE.md](vendor/mpv/SOURCE.md) and put `libmpv-2.dll` in `vendor\mpv`.
4. `build.cmd` makes `dist\Lastframe\Lastframe.exe`.

`run.cmd` starts it from source, and `.venv\Scripts\python -m pytest` runs the tests.

## Made with

[mpv](https://mpv.io) (libmpv), [python-mpv](https://github.com/jaseg/python-mpv), [PySide6](https://doc.qt.io/qtforpython-6/) and [PyInstaller](https://pyinstaller.org).
