from gcs.vehicle.commands import CommandTracker
from tests.test_failsafe import FakeClock

ARM = 400   # MAV_CMD_COMPONENT_ARM_DISARM


def make():
    clock = FakeClock()
    tracker = CommandTracker(3.0, clock)
    tracker.add("arm", ARM, lambda armed, mode: armed is True)
    return clock, tracker


def test_accepted_ack_confirms():
    _, tracker = make()
    (result,) = tracker.on_ack(ARM, 0)
    assert result.success and result.label == "arm"


def test_denied_ack_is_a_failure_with_a_reason():
    _, tracker = make()
    (result,) = tracker.on_ack(ARM, 2)
    assert not result.success and result.detail == "denied"


def test_in_progress_keeps_waiting():
    _, tracker = make()
    assert tracker.on_ack(ARM, 5) == []
    assert tracker.on_ack(ARM, 0)[0].success


def test_heartbeat_state_can_confirm_and_ack_is_then_ignored():
    _, tracker = make()
    assert tracker.on_state(armed=False, mode="MANUAL") == []
    assert tracker.on_state(armed=True, mode="MANUAL")[0].success
    assert tracker.on_ack(ARM, 0) == []        # already reported, no duplicate


def test_unanswered_command_times_out_once():
    clock, tracker = make()
    clock.now += 4.0
    assert tracker.expire()[0].detail == "no response from vehicle"
    assert tracker.expire() == []


def test_ack_for_other_command_is_ignored():
    _, tracker = make()
    assert tracker.on_ack(999, 0) == []