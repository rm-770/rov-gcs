"""Send one admin command from the command line.

Examples:
    python scripts\\admin_cli.py status
    python scripts\\admin_cli.py restart_service bridge
"""

import sys

from gcs.admin.client import AdminClient
from gcs.core.config import load_config


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: admin_cli.py <status|reboot|poweroff|restart_service> [service]")
    command = sys.argv[1]
    service = sys.argv[2] if len(sys.argv) > 2 else None

    cfg = load_config()["admin"]
    client = AdminClient(cfg["host"], cfg["port"], cfg["token"], cfg["timeout_s"])
    reply = client.request(command, service)
    print("OK" if reply.get("ok") else "FAILED")
    print(reply.get("output", ""))


if __name__ == "__main__":
    main()