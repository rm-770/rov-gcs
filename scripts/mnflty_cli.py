"""Send one MNFLTY command straight to the bridge.

Example: python scripts\\mnflty_cli.py pump_b on 20
"""

import socket
import sys

from gcs.core.config import load_config
from tether import mnflty as proto


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: mnflty_cli.py <payload> <action> [run time in 0.1 s]")
    payload, action = sys.argv[1], sys.argv[2]
    arg = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    payload_id, action_id = proto.lookup(payload, action)     # raises ValueError if invalid
    cfg = load_config()["payloads"]
    with socket.create_connection((cfg["host"], cfg["port"]), timeout=3) as sock:
        sock.sendall(proto.encode(proto.make_command(1, payload_id, action_id, arg)))
        parser = proto.FrameParser()
        while True:
            data = sock.recv(64)          # raises TimeoutError if nothing arrives within 3 s
            if not data:
                raise SystemExit("bridge closed the connection")
            frames = parser.feed(data)
            if frames:
                print(proto.describe(frames[0]))
                return


if __name__ == "__main__":
    main()