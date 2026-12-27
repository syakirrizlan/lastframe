"""Hands a video to the Lastframe that is already open."""
import ctypes
import hashlib
import os
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


def _name(data_dir):
    return "Lastframe-" + hashlib.sha256(os.path.normcase(os.path.abspath(data_dir)).encode()).hexdigest()[:16]


class Listener(QObject):
    asked = Signal(str)    # a video path, or "" to just come to the front

    def __init__(self, data_dir):
        super().__init__()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(_name(data_dir))

    def _connected(self):
        while (socket := self.server.nextPendingConnection()) is not None:
            socket.disconnected.connect(lambda s=socket: self._read(s))
            if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                self._read(socket)

    def _read(self, socket):
        if socket.property("done"):
            return
        socket.setProperty("done", True)
        self.asked.emit(bytes(socket.readAll()).decode("utf-8", "replace"))
        socket.deleteLater()

    def close(self):
        self.server.close()


def send(data_dir, video, seconds=3):
    """False if the open Lastframe does not answer."""
    ctypes.windll.user32.AllowSetForegroundWindow(-1)    # let the other window come to the front
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        socket = QLocalSocket()
        socket.connectToServer(_name(data_dir))
        if socket.waitForConnected(300):
            data = (video or "").encode()
            if data:
                socket.write(data)
                socket.waitForBytesWritten(1000)
            socket.disconnectFromServer()
            return True
        time.sleep(0.1)    # it may still be starting
    return False
