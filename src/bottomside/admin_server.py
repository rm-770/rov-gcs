"""Bottomside admin server (R33, R34). Runs on the vehicle-side computer, NOT in the GCS."""

import argparse
import hmac
import json
import logging
import os
import socketserver
import subprocess

import yaml

log = logging.getLogger(__name__)

MAX_REQUEST_BYTES = 4096                  # a request is a few dozen bytes; refuse anything huge
COMMANDS = ("status", "reboot", "poweroff", "restart_service")


def _run_process(argv, wait):
    """Run a command (a LIST, never a shell string). Returns (ok, output)."""
    try:
        if not wait:
            # Reboot and power-off never "finish", so start them and return immediately.
            subprocess.Popen(argv)
            return True, "started"
        done = subprocess.run(argv, check=False, capture_output=True, text=True, timeout=15)
        output = (done.stdout + done.stderr).strip()
        return done.returncode == 0, output or f"exit code {done.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"could not run command: {exc}"


def _dry_run(argv, wait):
    """Stand-in runner for testing: reports the command instead of running it."""
    return True, "dry-run: " + " ".join(argv)


class AdminDispatcher:
    """Validates a request and carries it out. No sockets here, so it is easy to test."""

    def __init__(self, token, services, dry_run=False, runner=None):
        self._token = token
        self._services = dict(services)      # name -> systemd unit: the whitelist
        # An explicit runner (used by tests) wins; otherwise choose by dry_run.
        self._runner = runner or (_dry_run if dry_run else _run_process)

    def handle(self, request):
        """Turn a request dict into a response dict: {"ok": bool, "output": str}."""
        if not isinstance(request, dict):
            return self._fail("malformed request")

        # compare_digest takes the same time however many characters match, so the token
        # cannot be guessed one character at a time. Encoding avoids errors on odd characters.
        supplied = str(request.get("token", "")).encode("utf-8")
        if not hmac.compare_digest(supplied, self._token.encode("utf-8")):
            log.warning("Rejected request: bad token")
            return self._fail("authentication failed")

        command = request.get("command")
        if command not in COMMANDS:
            return self._fail(f"unknown command; allowed: {', '.join(COMMANDS)}")
        log.info("Admin command: %s %s", command, request.get("service") or "")

        if command == "status":
            return self._status()
        if command == "restart_service":
            return self._restart(request.get("service"))
        if command == "reboot":
            ok, output = self._runner(["sudo", "-n", "systemctl", "reboot"], False)
        else:  # poweroff
            ok, output = self._runner(["sudo", "-n", "systemctl", "poweroff"], False)
        return {"ok": ok, "output": output}

    def _status(self):
        """Report the state of every whitelisted service."""
        lines = []
        for name, unit in self._services.items():
            # "systemctl is-active" prints the state (active, inactive, failed ...).
            _, output = self._runner(["systemctl", "is-active", unit], True)
            lines.append(f"{name}: {output}")
        return {"ok": True, "output": "\n".join(lines) or "no services configured"}

    def _restart(self, service):
        # The whitelist check: a client can only name a service, never supply a unit or command.
        if service not in self._services:
            return self._fail(f"service {service!r} is not in the whitelist")
        unit = self._services[service]
        ok, output = self._runner(["sudo", "-n", "systemctl", "restart", unit], True)
        return {"ok": ok, "output": output or f"restarted {unit}"}

    @staticmethod
    def _fail(message):
        return {"ok": False, "output": message}


class _Handler(socketserver.StreamRequestHandler):
    timeout = 5   # seconds: a silent client cannot hold a thread open forever

    def handle(self):
        try:
            line = self.rfile.readline(MAX_REQUEST_BYTES + 1)
            try:
                if len(line) > MAX_REQUEST_BYTES:
                    raise ValueError("request too large")
                request = json.loads(line.decode("utf-8"))
            except ValueError:   # includes bad JSON and bad UTF-8
                response = {"ok": False, "output": "malformed request"}
            else:
                response = self.server.dispatcher.handle(request)
            self.wfile.write((json.dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass   # the client vanished or timed out; nothing useful to do


class AdminServer(socketserver.ThreadingTCPServer):
    """A TCP server that handles each connection in its own thread."""

    daemon_threads = True
    # Lets the server restart quickly on Linux. Disabled on Windows, where the same option
    # would let another program steal the port.
    allow_reuse_address = os.name != "nt"

    def __init__(self, address, dispatcher):
        super().__init__(address, _Handler)
        self.dispatcher = dispatcher


def main():
    parser = argparse.ArgumentParser(description="Bottomside admin server")
    parser.add_argument("--config", default="config/bottomside.yaml")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    with open(args.config, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    if config["token"] == "change-me":
        log.warning("The token is still the default 'change-me'. Change it before real use.")
    dispatcher = AdminDispatcher(
        config["token"], config["services"], dry_run=config.get("dry_run", False)
    )
    with AdminServer((config["host"], config["port"]), dispatcher) as server:
        log.info("Admin server on %s:%s (dry_run=%s)", config["host"], config["port"],
                 config.get("dry_run", False))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log.info("Admin server stopping")


if __name__ == "__main__":
    main()