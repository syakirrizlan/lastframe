# Lastframe plan

Status: **Stage 5 built, waiting for the hand test.** Stages 1 to 4 passed on 2026-12-28. All six recommended answers below were accepted on 2026-12-27.
Source: a private handover document. It wins unless a change below is approved.

## Target

One Windows 11 PC with an NVIDIA graphics card, an SDR 1080p screen and Python 3.11. The library is a folder tree of `.mkv` and `.mp4` files.

## Stack

- Python 3.11 + PySide6. The GPU and libmpv do the video work, so Python's speed does not matter here.
- `python-mpv` + `libmpv-2.dll`. Candidate: the plain x86_64 `mpv-dev` build from shinchiro, linked from mpv.io (20261210, about 32 MB).
- SQLite in `%LOCALAPPDATA%\Lastframe\`, set to flush each save to disk so it survives a power cut.
- pytest for tests, PyInstaller in Stage 5.
- Latest versions on PyPI today: PySide6 6.12.1, python-mpv 1.0.8, pytest 9.2.0, PyInstaller 6.22.3. All accept Python 3.11. Pin what we install.
- The virtual environment and mpv live in the project folder, ignored by Git.

## Folder structure

```
Lastframe/
  CLAUDE.md
  docs/PLAN.md
  assets/              logo files, copied unchanged
  vendor/mpv/          libmpv-2.dll (not in Git; source and version noted)
  src/lastframe/
    app.py             start-up, single instance, clean shutdown
    paths.py           long paths, safe file replacement
    db.py              SQLite: videos, positions, sessions, settings
    resume.py          when to save, where to start, finished rule
    player/            mpv wrapper, video window, controls
    library/           scan, titles, series, moves and copies, folder watching
    textfiles/         watch-progress.txt and watch-list.txt
    vlc_import.py      read-only import of VLC positions
    ui/                library window, settings
  tests/               logic tests on temporary folders and generated clips
```

`resume`, `library`, `textfiles` and `vlc_import` do not depend on Qt or mpv, so they can be tested alone.

## How the important parts work

- **Resume:** Lastframe's database is the only source. mpv's own watch-later feature stays off. Start with an exact seek, not the nearest keyframe.
- **Sessions:** opening a video creates an open session row; autosaves update it. A normal close writes one text line. An open row found at start-up means a crash, so the missing line is written then.
- **Closing:** save, write the line, then stop mpv. Also handle Windows shutdown.
- **Real folder safety:** through Stage 2 the app only reads the real library. Text file writing stays off there until Stage 3 is approved.
- **Missing drive:** if the root is unavailable, keep everything. Never treat it as mass deletion.

## Risks

| Risk | Plan |
|---|---|
| Controls over embedded video flicker | Stage 1: controls below the video. Fullscreen: test a separate borderless control window; fall back to mpv's own controller. |
| mpv callbacks on another thread | Only Qt signals cross over. |
| Some video paths are longer than 260 characters. Normal Windows calls cannot see them, and neither can the tracker. | Use the `\\?\` long-path form everywhere. Prove that libmpv opens it in Stage 1. |
| The tracker rewrites text files without locking | Re-read just before replacing, check afterwards, and restore our line if it was lost. The gap becomes very small, not zero. |
| `watch-list.txt` differs between programs | Run the real tracker script against a temporary folder in tests and compare the output byte for byte. |
| HDR on this screen | Assume it needs converting to SDR. Judge by eye in Stage 1. |
| No ffmpeg for test clips | Try mpv's own encoder first. Ask before downloading ffmpeg. |

## Where I disagree with the handover, or it needs a rule

1. **95% is too late for episodes.** Episodes are often stopped when the credits start, at about 93-95%, so 95% would leave them unfinished. Proposed default: 93%.
2. **Import videos in "watched" folders as finished,** keeping the exact time. Otherwise those episodes fill Continue watching.
3. **Match VLC positions by file name when the old path is gone.** VLC entries keep pointing to where a file was before it moved.
4. **Identical copies.** "Every video appears once" conflicts with keeping copies apart. Proposed: one entry marked "2 copies" with one shared position. Text lines go beside the copy that was opened.
5. **Restarting a finished video overwrites its old time.** Proposed: keep every session's stop position in the history.
6. **VLC viewing after the first import.** Proposed: a newer line in `watch-progress.txt` with an exact time updates Lastframe. An estimate never replaces an exact time.
7. **`watch-list.txt` shows "S01E04" with no series name** when only the folder has it, because `Get-Title` works that way. Match it there, and show the full name inside Lastframe.
8. **Subtitles can be in `Subs` subfolders,** not next to the video. Load those as well.

## Stages

| Stage | Result | Main proof |
|---|---|---|
| 1 | Open, play, seek, close, resume | Stop at 0:00:10, 0:40:00 and 30 s before the end; kill from Task Manager; x264, x265 10-bit and 4K files |
| 2 | Library, search, Continue watching, import | Every video listed once, VLC times visible |
| 3 | Both text files | One movie in VLC and one in Lastframe both appear in `watch-list.txt` |
| 4 | Fullscreen, tracks, subtitles, shortcuts, next episode, moves | A full movie without VLC |
| 5 | Packaged app | Runs without a terminal; uninstall leaves videos and text files alone |

Stop after each stage with a short hand-test checklist. Commit locally after each stage. Never push without "push".

## Learned in Stage 1

- libmpv opens paths over 260 characters as they are. Python's file functions need the `\\?\` form.
- mpv's build can encode the test clips, so ffmpeg is not needed.
- A video can be mostly empty and still have the right name and size, so **name and size do not prove that two copies are equally good**. Stage 2 must open the complete copy and mark the broken one.
- HDR is not tested yet: no intact HDR file was available.
- Fullscreen controls work as a separate borderless window over the video.

## Learned in Stage 2

- One recursive watch on the root shows live changes without locking the folders inside it.
- Finished is set at 93% and never removes the time. Watching past the first minute of a finished video clears it.
- Unfinished downloads are found by reading 12 small samples per file. Small gaps can be missed.
- In tests, `QTest.qWait` holds the Python lock, so background threads stop. Use a `QEventLoop`.

## Learned in Stage 3

- `watch-list.txt` is byte for byte the same as the tracker writes, tested against the real script. That test needs a private copy of it and is skipped without one.
- A session line stays queued in the database until it is in the file, so locks, an unplugged drive or a crash only delay it.
- Lines are checked again 3 seconds after writing, in case the tracker wrote at the same moment.
- Test windows that run in parallel take focus from each other, so shortcut keys may not arrive.

## Learned in Stage 4

- A finished video starts from the beginning and offers "Resume at ..." for 30 seconds. This settles the conflict between "resume 30 seconds before the end" and "finished videos start over". Looking at the first minute does not lose the old time.
- Track choices are stored per series (by language and title, not number) and per movie.
- mpv pauses by itself at the end of a file, so seeking back from there has to unpause.
- Marking a video by hand changes only Lastframe's database, not the tracker's text files.

## Learned in Stage 5

- The package is a folder of about 230 MB, half of it libmpv. It needs no Python on the PC.
- "Open with" starts a second Lastframe, which hands the video to the open one and exits.
- The "Open with" entry is per user, off by default and only adds to the list. It never touches the default player.

## Questions (all accepted as recommended)

1. Python + PySide6? Recommended: yes.
2. Library look? Recommended: a list, with a still of the frame where you stopped in Continue watching. The other option is a poster grid, which offline would use stills from the videos. Mock-ups of both come before Stage 2.
3. After an episode? Recommended: play the next one after a 10-second countdown with Cancel.
4. Finished at 93% instead of 95%? Recommended: yes.
5. Identical copies as one entry with a shared position? Recommended: yes.
6. May I download PySide6, python-mpv, pytest and the mpv build for Stage 1?
