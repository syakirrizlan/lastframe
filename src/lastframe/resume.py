"""When to save a position and where to start. No Qt or mpv in here."""
from lastframe import paths

# Stopped this close to the very end: there is nothing left to resume
END_MARGIN = 1.0


def start_position(position, duration):
    if not position or position < 0:
        return 0.0
    if duration and position >= duration - END_MARGIN:
        return 0.0
    return position


class Recorder:
    """Records one video at a time.

    `snapshot` returns (path, position, duration) as the player sees them right now.
    Asking at save time, and checking the path, means one video's time can never be
    stored on another while they are being switched.
    """

    def __init__(self, db, snapshot, ended=lambda: None):
        self.db = db
        self.ended = ended    # called after a session is saved and closed
        self.snapshot = snapshot
        self.path = None
        self.session = None
        self.ready = False
        self.stopped_at = 0.0    # for a finished video, which starts over: where it was stopped

    def open(self, path):
        """Finish the current video and begin another. Returns the start position."""
        self.close()
        video = self.db.video(path)
        self.session = self.db.start_session(video["id"])
        self.path = video["path"]
        start = start_position(video["position"], video["duration"])
        self.stopped_at = start if video["finished"] else 0.0
        return 0.0 if video["finished"] else start

    def playback_ready(self):
        """The player has landed on its start position. Earlier times are not real."""
        if self.session is not None:
            self.ready = True

    def save(self):
        """Returns the saved position, or None if there was nothing safe to save."""
        if not self.ready:
            return None
        path, position, duration = self.snapshot()
        if path is None or position is None or not paths.same(path, self.path):
            return None
        position = max(0.0, position)
        self.db.save(self.session, position, duration)
        return position

    def close(self):
        if self.session is None:
            return
        try:
            self.save()
            self.db.end_session(self.session)
        finally:
            self.path = self.session = None
            self.ready = False
        self.ended()
