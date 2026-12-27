"""SQLite storage: the source of truth for positions."""
import os
import sqlite3
from datetime import datetime

from lastframe import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id         INTEGER PRIMARY KEY,
    path_key   TEXT NOT NULL UNIQUE,   -- normalised for case-insensitive lookup
    path       TEXT NOT NULL,
    size       INTEGER,
    duration   REAL,
    position   REAL,                   -- seconds; NULL = never played
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY,
    video_id   INTEGER NOT NULL REFERENCES videos(id),
    started_at TEXT NOT NULL,
    updated_at TEXT,
    ended_at   TEXT,                   -- NULL = still open, or the app crashed
    position   REAL,                   -- NULL = playback never started
    crashed    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


# Added after the first version, so they are also added to existing databases
VIDEO_COLUMNS = {
    "name_key": "TEXT",                            # file name, normalised; with size it identifies copies and moves
    "mtime": "REAL",
    "present": "INTEGER NOT NULL DEFAULT 0",       # seen in the library folder by the last scan
    "finished": "INTEGER NOT NULL DEFAULT 0",      # a label only: it never removes the position
    "estimated": "INTEGER NOT NULL DEFAULT 0",     # the position is a guess from the VLC tracker
    "incomplete": "INTEGER",                       # NULL = not checked yet
}
SESSION_COLUMNS = {
    "line_due": "INTEGER NOT NULL DEFAULT 0",      # still has to be written to watch-progress.txt
}
FINISHED_PERCENT = 93      # the default; it is a setting
# Looking at the start of a finished video changes nothing. Watching on past this does.
REWATCH_AFTER = 60


def now():
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, file):
        if os.path.dirname(file):
            os.makedirs(os.path.dirname(file), exist_ok=True)
        self.con = sqlite3.connect(file, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        # FULL flushes every save to disk, so it survives a power cut
        self.con.execute("PRAGMA synchronous=FULL")
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.executescript(SCHEMA)
        self._upgrade()

    def _upgrade(self):
        existing = {r["name"] for r in self.con.execute("PRAGMA table_info(videos)")}
        with self.transaction():
            for name, kind in VIDEO_COLUMNS.items():
                if name not in existing:
                    self.con.execute(f"ALTER TABLE videos ADD COLUMN {name} {kind}")
            existing_sessions = {r["name"] for r in self.con.execute("PRAGMA table_info(sessions)")}
            for name, kind in SESSION_COLUMNS.items():
                if name not in existing_sessions:
                    self.con.execute(f"ALTER TABLE sessions ADD COLUMN {name} {kind}")
            for r in self.con.execute("SELECT id, path_key FROM videos WHERE name_key IS NULL").fetchall():
                self.update(r["id"], name_key=os.path.basename(r["path_key"]))
            if "finished" not in existing:
                self.con.execute("UPDATE videos SET finished = 1 WHERE position >= duration * ?", (self.finished_at,))
            self.con.execute("CREATE INDEX IF NOT EXISTS same_file ON videos (name_key, size)")

    def close(self):
        self.con.close()

    def setting(self, name, default):
        """A saved setting, converted to the type of its default."""
        row = self.con.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return default if row is None else type(default)(row["value"])

    def set_setting(self, name, value):
        self.con.execute(
            "INSERT INTO settings VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
            (name, str(value)),
        )

    @property
    def finished_at(self):
        return self.setting("finished_percent", FINISHED_PERCENT) / 100

    def video(self, path):
        """The row for a video, created if it is new."""
        path = paths.normal(path)
        key = os.path.normcase(path)
        size = os.path.getsize(paths.extended(path))
        row = self.con.execute("SELECT * FROM videos WHERE path_key = ?", (key,)).fetchone()
        if row is None:
            self.add(path, size)
            row = self.con.execute("SELECT * FROM videos WHERE path_key = ?", (key,)).fetchone()
        return row

    def videos(self):
        return self.con.execute("SELECT * FROM videos").fetchall()

    def add(self, path, size, mtime=None):
        """Add a file. A copy of a known video starts with that video's position."""
        key = os.path.normcase(path)
        name = os.path.basename(key)
        twin = self.con.execute(
            "SELECT * FROM videos WHERE name_key = ? AND size = ? ORDER BY updated_at DESC LIMIT 1", (name, size)
        ).fetchone()
        shared = ("duration", "position", "updated_at", "finished", "estimated")
        values = [twin[c] for c in shared] if twin else [None, None, None, 0, 0]
        return self.con.execute(
            "INSERT INTO videos (path_key, path, name_key, size, mtime, present, duration, position, updated_at, "
            "finished, estimated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key, path, name, size, mtime, int(mtime is not None), *values),
        ).lastrowid

    def update(self, video_id, **columns):
        names = ", ".join(f"{c} = ?" for c in columns)
        self.con.execute(f"UPDATE videos SET {names} WHERE id = ?", (*columns.values(), video_id))

    def _update_copies(self, video_id, assignments, values):
        self.con.execute(
            f"UPDATE videos SET {assignments} WHERE (name_key, size) = "
            "(SELECT name_key, size FROM videos WHERE id = ?)", (*values, video_id))

    def set_position(self, video_id, position, duration, when, estimated=False):
        """Store a position on a video and its identical copies, and label it finished if it is."""
        row = self.con.execute("SELECT finished, position FROM videos WHERE id = ?", (video_id,)).fetchone()
        if row["finished"] and row["position"] is not None and position < REWATCH_AFTER:
            return
        self._update_copies(
            video_id,
            "position = ?1, duration = COALESCE(?2, duration), updated_at = ?3, estimated = ?4, "
            "finished = CASE WHEN ?1 >= COALESCE(?2, duration) * ?5 THEN 1 "
            "WHEN ?1 < ?6 THEN finished "
            "ELSE finished AND COALESCE(?2, duration) IS NULL END",
            (position, duration, when, int(estimated), self.finished_at, REWATCH_AFTER))

    def mark_finished(self, video_id, when=None):
        self._update_copies(video_id, "finished = 1, updated_at = COALESCE(?, updated_at)", (when,))

    def set_duration(self, video_id, duration):
        self._update_copies(
            video_id, "duration = ?1, finished = MAX(finished, COALESCE(position >= ?1 * ?2, 0))",
            (duration, self.finished_at))

    def mark_unfinished(self, video_id):
        self._update_copies(video_id, "finished = 0", ())

    def start_session(self, video_id):
        return self.con.execute(
            "INSERT INTO sessions (video_id, started_at, line_due) VALUES (?, ?, ?)",
            (video_id, now(), self.setting("text_files", 0)),
        ).lastrowid

    def save(self, session_id, position, duration):
        """Store the position on the session and its video, both or neither."""
        when = now()
        with self.transaction():
            self.con.execute(
                "UPDATE sessions SET position = ?, updated_at = ? WHERE id = ?", (position, when, session_id)
            )
            video = self.con.execute("SELECT video_id FROM sessions WHERE id = ?", (session_id,)).fetchone()[0]
            self.set_position(video, position, duration, when)

    def end_session(self, session_id):
        self.con.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now(), session_id))

    def lines_due(self):
        """Ended sessions whose line is not in watch-progress.txt yet, oldest first."""
        return self.con.execute(
            "SELECT s.id, s.position, s.updated_at, v.path, v.duration FROM sessions s JOIN videos v ON v.id = s.video_id "
            "WHERE s.line_due = 1 AND s.ended_at IS NOT NULL AND s.position IS NOT NULL ORDER BY s.updated_at"
        ).fetchall()

    def line_written(self, session_id):
        self.con.execute("UPDATE sessions SET line_due = 0 WHERE id = ?", (session_id,))

    def line_lost(self, session_id):
        self.con.execute("UPDATE sessions SET line_due = 1 WHERE id = ?", (session_id,))

    def recover(self):
        """Close sessions left open by a crash. Call only when no other copy is running."""
        rows = self.con.execute("SELECT * FROM sessions WHERE ended_at IS NULL").fetchall()
        self.con.execute(
            "UPDATE sessions SET ended_at = COALESCE(updated_at, started_at), crashed = 1 WHERE ended_at IS NULL"
        )
        return rows

    def transaction(self):
        return _Transaction(self.con)


class _Transaction:
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.con.execute("ROLLBACK" if kind else "COMMIT")
