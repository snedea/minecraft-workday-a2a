"""A minimal Minecraft RCON client (the Source RCON protocol), so the relay can talk to players without a plugin.

Turn RCON on in server.properties:  enable-rcon=true, rcon.port=25575, rcon.password=<a long random password>
Keep the RCON port closed to the internet: run the relay on the same machine or network as the server.
"""
from __future__ import annotations

import socket
import struct
import threading

AUTH, COMMAND = 3, 2


class Rcon:
    def __init__(self, host: str, port: int, password: str, timeout: float = 10) -> None:
        self.addr, self.password, self.timeout = (host, port), password, timeout
        self.sock: socket.socket | None = None
        self.lock = threading.Lock()
        self.next_id = 1

    def _packet(self, kind: int, body: str) -> int:
        pid, self.next_id = self.next_id, self.next_id + 1
        data = struct.pack("<ii", pid, kind) + body.encode("utf-8") + b"\x00\x00"
        self.sock.sendall(struct.pack("<i", len(data)) + data)   # type: ignore[union-attr]
        return pid

    def _read(self) -> tuple[int, str]:
        size = struct.unpack("<i", self._exact(4))[0]
        data = self._exact(size)
        pid = struct.unpack("<i", data[:4])[0]
        return pid, data[8:-2].decode("utf-8", errors="replace")

    def _exact(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))   # type: ignore[union-attr]
            if not chunk:
                raise ConnectionError("RCON connection closed")
            buf += chunk
        return buf

    def connect(self) -> None:
        self.sock = socket.create_connection(self.addr, timeout=self.timeout)
        self._packet(AUTH, self.password)
        pid, _ = self._read()
        if pid == -1:
            self.close()
            raise PermissionError("RCON refused the password (rcon.password in server.properties)")

    def command(self, cmd: str) -> str:
        """Run one server command, reconnecting once if the connection dropped."""
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.sock is None:
                        self.connect()
                    self._packet(COMMAND, cmd)
                    return self._read()[1]
                except (OSError, ConnectionError):
                    self.close()
                    if attempt == 2:
                        raise
        return ""

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            finally:
                self.sock = None
