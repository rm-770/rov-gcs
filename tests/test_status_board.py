from gcs.core.events import AdminResponse, Alert, CameraStatus, LinkStatus, Telemetry
from gcs.gui.status import BAD, OK, StatusBoard
from tests.test_failsafe import FakeClock


def by_name(rows):
    return {row.name: row for row in rows}


def test_links_and_cameras_get_levels():
    board = StatusBoard([0, 1], FakeClock())
    board.on_vehicle(LinkStatus(True, "vehicle 1"))
    board.on_camera(CameraStatus(1, False))
    rows = by_name(board.link_rows())
    assert rows["MAVLink"].level == OK
    assert rows["Camera 1"].level == BAD and rows["Camera 1"].text == "OFFLINE"


def test_admin_refusal_is_not_a_link_failure():
    board = StatusBoard([], FakeClock())
    board.on_admin(AdminResponse("reboot", None, False, "authentication failed"))
    assert by_name(board.link_rows())["Admin"].level == OK
    board.on_admin(AdminResponse("status", None, False, "admin connection failed: refused"))
    assert by_name(board.link_rows())["Admin"].level == BAD


def test_low_battery_is_flagged():
    board = StatusBoard([], FakeClock())
    board.on_telemetry(Telemetry(armed=True, battery_v=13.1, battery_pct=15))
    assert by_name(board.vehicle_rows())["Battery"].level == BAD


def test_stale_telemetry_is_not_shown_as_current():
    clock = FakeClock()
    board = StatusBoard([], clock)
    board.on_telemetry(Telemetry(armed=False, depth_m=1.0))
    clock.now += 10.0
    rows = board.vehicle_rows()
    assert [row.name for row in rows] == ["Telemetry"] and rows[0].level == BAD


def test_alert_banner_expires():
    clock = FakeClock()
    board = StatusBoard([], clock)
    board.on_alert(Alert("critical", "FAILSAFE"))
    assert board.active_alert().message == "FAILSAFE"
    clock.now += 60.0
    assert board.active_alert() is None