import threading

from bottomside.admin_server import AdminDispatcher, AdminServer
from gcs.admin.client import AdminClient

SERVICES = {"bridge": "bridge.service", "camera": "camera.service"}


def make_dispatcher():
    return AdminDispatcher("secret", SERVICES, dry_run=True)


def test_wrong_token_is_rejected():
    reply = make_dispatcher().handle({"token": "nope", "command": "status"})
    assert reply["ok"] is False


def test_missing_token_is_rejected():
    assert make_dispatcher().handle({"command": "status"})["ok"] is False


def test_unknown_command_is_rejected():
    reply = make_dispatcher().handle({"token": "secret", "command": "format_disk"})
    assert reply["ok"] is False


def test_non_dict_request_is_rejected():
    assert make_dispatcher().handle(["status"])["ok"] is False


def test_restart_of_whitelisted_service_works():
    reply = make_dispatcher().handle(
        {"token": "secret", "command": "restart_service", "service": "bridge"}
    )
    assert reply["ok"] is True
    assert "bridge.service" in reply["output"]


def test_restart_of_non_whitelisted_service_is_refused():
    reply = make_dispatcher().handle(
        {"token": "secret", "command": "restart_service", "service": "sshd"}
    )
    assert reply["ok"] is False
    assert "whitelist" in reply["output"]


def test_status_lists_every_service():
    reply = make_dispatcher().handle({"token": "secret", "command": "status"})
    assert "bridge:" in reply["output"] and "camera:" in reply["output"]


def test_power_commands_use_the_runner():
    calls = []

    def fake_runner(argv, wait):
        calls.append(argv)
        return True, "started"

    dispatcher = AdminDispatcher("secret", SERVICES, runner=fake_runner)
    dispatcher.handle({"token": "secret", "command": "reboot"})
    assert calls == [["sudo", "-n", "systemctl", "reboot"]]


def test_full_round_trip_over_a_real_socket():
    # Port 0 means "let the OS pick any free port", so tests never clash with real servers.
    server = AdminServer(("127.0.0.1", 0), make_dispatcher())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        good = AdminClient("127.0.0.1", port, "secret", timeout=3).request("status")
        bad = AdminClient("127.0.0.1", port, "wrong", timeout=3).request("status")
    finally:
        server.shutdown()
        server.server_close()
    assert good["ok"] is True
    assert bad["ok"] is False


def test_client_reports_an_unreachable_server_instead_of_raising():
    reply = AdminClient("127.0.0.1", 1, "secret", timeout=1).request("status")
    assert reply["ok"] is False