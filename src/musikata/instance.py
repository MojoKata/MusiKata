"""One MusiKata at a time (R1.6), as far as running without a window needs it (R20.8): a local
socket, one per user and data folder (`name_for`), that the running MusiKata listens on
(`Server`); MusiKata started again hands its arguments over it (`hand_over`) and exits, and the
running one shows its window, made again when it was released (musikata.tray). Opening the files
handed over and switching roots (R1.6, R1.7) come with the slice that builds them; for now the
running MusiKata logs what it was handed and shows its window.

What a message holds is a plain function both ways (`message`, `arguments`): one line of JSON,
`{"argv": [...]}`; anything else, from another program or a later version, reads as no arguments,
and still shows the window."""

from __future__ import annotations

import getpass
import hashlib
import json
import logging
from collections.abc import Mapping, Sequence

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

log = logging.getLogger(__name__)

HAND_OVER_MS = 5_000  # a ceiling only: a running MusiKata answers a local socket at once
MOST = 1 << 20  # a message's bytes, at most


def name_for(data_folder: str, user: str) -> str:
    """The socket's name: one per user and data folder (R1.6), so two people, or a test's own
    folder, never meet another's MusiKata; short, as a Unix socket's path must be."""
    digest = hashlib.sha256(f"{user}\0{data_folder}".encode()).hexdigest()[:16]
    return f"musikata-{digest}"


def user_name(env: Mapping[str, str]) -> str:
    """Who runs MusiKata, as the socket's name tells people apart."""
    try:
        return getpass.getuser()
    except Exception:  # no name in the environment or the password database
        return env.get("HOME", "") or env.get("USERPROFILE", "")


def message(argv: Sequence[str]) -> bytes:
    """What MusiKata started again sends: its arguments, as one line of JSON."""
    return json.dumps({"argv": list(argv)}, ensure_ascii=False).encode("utf-8") + b"\n"


def arguments(data: bytes) -> list[str]:
    """The arguments a message holds; none when it isn't one (`message`'s shape)."""
    try:
        found = json.loads(data.decode("utf-8", errors="replace"))
    except ValueError:
        return []
    argv = found.get("argv") if isinstance(found, dict) else None
    if not isinstance(argv, list):
        return []
    return [a for a in argv if isinstance(a, str)]


def hand_over(name: str, argv: Sequence[str], wait_ms: int = HAND_OVER_MS) -> bool:
    """MusiKata started again (R1.6): `argv` handed to the MusiKata listening on `name`; True
    when one took it, False when none is running (or a crashed one left its socket behind)."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(wait_ms):
        return False
    socket.write(message(argv))
    sent = socket.waitForBytesWritten(wait_ms)
    socket.disconnectFromServer()
    if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        socket.waitForDisconnected(wait_ms)
    return sent


class Server(QObject):
    """The running MusiKata's end (R1.6): `asked` with the arguments of each MusiKata started
    again."""

    asked = Signal(list)

    def __init__(self, name: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = name
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._connected)
        self._buffers: dict[QLocalSocket, bytes] = {}

    def listen(self) -> bool:
        """Listens on its name; a socket a crashed MusiKata left there is removed first. False,
        logged, when it can't."""
        if self._server.listen(self.name):
            return True
        QLocalServer.removeServer(self.name)
        if self._server.listen(self.name):
            return True
        log.warning("can't listen on %s: %s; MusiKata started again won't find this one",
                    self.name, self._server.errorString())  # fmt: skip
        return False

    def close(self) -> None:
        self._server.close()

    @Slot()
    def _connected(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            self._buffers[socket] = b""
            # slots of this object's own, never lambdas: Qt lets go of them with it (A1.3)
            socket.readyRead.connect(self._read)
            socket.disconnected.connect(self._done)

    def _socket(self) -> QLocalSocket | None:
        socket = self.sender()
        return socket if isinstance(socket, QLocalSocket) else None

    @Slot()
    def _read(self) -> None:
        socket = self._socket()
        if socket is None or socket not in self._buffers:
            return
        data = self._buffers[socket] + bytes(socket.readAll().data())
        line, newline, _rest = data.partition(b"\n")
        if newline or len(data) > MOST:
            self._buffers[socket] = b""
            self._handed(line)
        else:
            self._buffers[socket] = data

    @Slot()
    def _done(self) -> None:
        socket = self._socket()
        if socket is None:
            return
        left = self._buffers.pop(socket, b"")
        if left:  # closed before its newline: what came is read as it is
            self._handed(left)
        socket.deleteLater()

    def _handed(self, data: bytes) -> None:
        argv = arguments(data)
        log.info("MusiKata started again, with %s: its window shown", argv)
        self.asked.emit(argv)
