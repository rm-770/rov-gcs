import pytest

from gcs.vehicle.motion import NEUTRAL, EdgeDetector, to_manual_control


def test_no_input_gives_neutral():
    assert to_manual_control({}, {}) == NEUTRAL


def test_full_surge_and_yaw():
    x, y, z, r = to_manual_control({"surge": 1.0, "yaw": -1.0}, {})
    assert (x, y, z, r) == (1000, 0, 500, -1000)


def test_heave_is_centred_on_500():
    assert to_manual_control({"heave": 1.0}, {})[2] == 1000    # full up
    assert to_manual_control({"heave": -1.0}, {})[2] == 0      # full down


def test_keyboard_keys_drive_axes():
    x, y, _, _ = to_manual_control({}, {"surge_forward": True, "sway_left": True})
    assert (x, y) == (1000, -1000)


def test_opposite_keys_cancel():
    buttons = {"surge_forward": True, "surge_backward": True}
    assert to_manual_control({}, buttons)[0] == 0


def test_stick_and_key_together_are_clamped():
    assert to_manual_control({"surge": 0.8}, {"surge_forward": True})[0] == 1000


def test_gain_limits_output():
    assert to_manual_control({"surge": 1.0}, {}, gain=0.5)[0] == 500


def test_gain_is_clamped_to_valid_range():
    assert to_manual_control({"surge": 1.0}, {}, gain=5.0)[0] == 1000


def test_edge_detector_reports_each_press_once():
    edges = EdgeDetector()
    assert edges.update({"arm": True}) == {"arm"}
    assert edges.update({"arm": True}) == set()      # still held: no new edge
    assert edges.update({"arm": False}) == set()
    assert edges.update({"arm": True}) == {"arm"}    # released then pressed again


@pytest.mark.parametrize("axes", [{"surge": 5.0}, {"surge": -5.0}])
def test_out_of_range_stick_is_clamped(axes):
    assert abs(to_manual_control(axes, {})[0]) == 1000