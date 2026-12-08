import pytest

from gcs.core.events import PayloadRequest
from gcs.payloads.controls import ButtonControls, parse_binding


def test_binding_with_and_without_run_time():
    assert parse_binding("pump_a on 50") == PayloadRequest("pump_a", "on", 50)
    assert parse_binding("gripper_a open") == PayloadRequest("gripper_a", "open", 0)


@pytest.mark.parametrize("text", ["gripper_a on", "nope open", "pump_a", "pump_a on 999"])
def test_bad_bindings_fail_at_startup(text):
    with pytest.raises(ValueError):
        parse_binding(text)


def test_a_press_fires_once_until_released():
    controls = ButtonControls({"gripper_open": "gripper_a open"})
    assert controls.update({"gripper_open": True}) == [PayloadRequest("gripper_a", "open", 0)]
    assert controls.update({"gripper_open": True}) == []        # still held
    assert controls.update({"gripper_open": False}) == []
    assert len(controls.update({"gripper_open": True})) == 1    # pressed again