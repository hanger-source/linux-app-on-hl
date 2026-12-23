# SPDX-License-Identifier: Apache-2.0
"""One private connection between the display and AppKit event loops."""
import json

from gi.repository import GLib

LIMIT = 256 * 1024


class Channel:
    def __init__(self, sock, receive, disconnected):
        self.sock = sock
        self.sock.setblocking(False)
        self.receive = receive
        self.disconnected = disconnected
        self.pending = bytearray()
        self.outgoing = bytearray()
        self.writer = 0
        self.reader = GLib.io_add_watch(sock.fileno(), GLib.PRIORITY_DEFAULT,
                                        GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self._read)

    def send(self, message):
        payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        if len(payload) + len(self.outgoing) > LIMIT:
            raise ValueError("Document request too large")
        if not self.reader:
            raise ConnectionError("Document channel closed")
        self.outgoing.extend(payload)
        if not self.writer:
            self.writer = GLib.io_add_watch(self.sock.fileno(), GLib.PRIORITY_DEFAULT,
                                            GLib.IO_OUT | GLib.IO_HUP | GLib.IO_ERR, self._write)

    def _write(self, source, condition):
        try:
            written = self.sock.send(self.outgoing)
            if not written:
                raise ConnectionError
            del self.outgoing[:written]
        except BlockingIOError:
            return True
        except OSError:
            self.writer = 0
            self.close()
            return False
        if self.outgoing:
            return True
        self.writer = 0
        return False

    def _read(self, source, condition):
        try:
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError
            self.pending.extend(data)
            while b"\n" in self.pending:
                n = self.pending.index(b"\n")
                if n >= LIMIT:
                    raise ValueError
                message = json.loads(self.pending[:n])
                del self.pending[:n + 1]
                if not isinstance(message, dict):
                    raise ValueError
                self.receive(message)
            if len(self.pending) >= LIMIT:
                raise ValueError
            return True
        except BlockingIOError:
            return True
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, GLib.Error) as exc:
            if not isinstance(exc, ConnectionError):
                print("File channel failed:", type(exc).__name__, flush=True)
            self.reader = 0
            self.close()
            return False

    def close(self):
        if self.sock.fileno() < 0:
            return
        for source in (self.reader, self.writer):
            if source:
                GLib.source_remove(source)
        self.reader = self.writer = 0
        self.sock.close()
        self.disconnected()
