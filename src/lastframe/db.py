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

    def video(self, path):
        """The row for a video, created if it is new."""
        path = paths.normal(path)
        key = os.path.normcase(path)
        self.con.execute(
            "INSERT INTO videos (path_key, path, size) VALUES (?, ?, ?) ON CONFLICT(path_key) DO NOTHING",
            (key, path, os.path.getsize(paths.extended(path))),
        )
        return self.con.execute("SELECT * FROM videos WHERE path_key = ?", (key,)).fetchone()

    def start_session(self, video_id):
        return self.con.execute(
            "INSERT INTO sessions (video_id, started_at) VALUES (?, ?)", (video_id, now())
        ).lastrowid

    def save(self, session_id, position, duration):
        """Store the position on the session and its video, both or neither."""
        when = now()
        with self._transaction():
            self.con.execute(
                "UPDATE sessions SET position = ?, updated_at = ? WHERE id = ?", (position, when, session_id)
            )
            self.con.execute(
                "UPDATE videos SET position = ?, duration = COALESCE(?, duration), updated_at = ? "
                "WHERE id = (SELECT video_id FROM sessions WHERE id = ?)",
                (position, duration, when, session_id),
            )

    def end_session(self, session_id):
        self.con.execute("UPDATE sessions SET ended_at = ? WHERE id = ?", (now(), session_id))

    def recover(self):
        """Close sessions left open by a crash. Call only when no other copy is running."""
        rows = self.con.execute("SELECT * FROM sessions WHERE ended_at IS NULL").fetchall()
        self.con.execute(
            "UPDATE sessions SET ended_at = COALESCE(updated_at, started_at), crashed = 1 WHERE ended_at IS NULL"
        )
        return rows

    def _transaction(self):
        return _Transaction(self.con)


class _Transaction:
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        self.con.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.con.execute("ROLLBACK" if kind else "COMMIT")
