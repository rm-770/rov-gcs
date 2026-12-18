"""Admin client (R33): sends one command to the bottomside admin server."""

import json
import socket

# Replies that start with this mean "could not reach the server" (as opposed to a reply that says no).
CONNECTION_FAILED = "admin connection failed"


class AdminClient:
    def __init__(self, host, port, token, timeout=20.0):
        self._host = host
        self._port = port
        self._token = token
        self._timeout = timeout
        self._active = None       # the socket of the request in flight, so abort() can reach it

    def request(self, command, service=None):
        """Send a command and return the reply dict. Never raises: failures become ok=False."""
        payload = {"token": self._token, "command": command, "service": service}
        sock = None
        try:
            # create_connection applies the timeout to connecting AND to reading the reply.
            sock = socket.create_connection((self._host, self._port), self._timeout)
            self._active = sock
            sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            reply = sock.makefile("r", encoding="utf-8").readline()
            if not reply:
                return {"ok": False, "output": "server closed the connection without a reply"}
            return json.loads(reply)
        except (OSError, ValueError) as exc:
            return {"ok": False, "output": f"{CONNECTION_FAILED}: {exc}"}
        finally:
            self._active = None
            if sock is not None:
                sock.close()

    def abort(self):
        """Unblock a request that is waiting for a reply (used at shutdown). Safe from any thread."""
        sock = self._active
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass