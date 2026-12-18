from gcs.payloads.state import PayloadTracker
from tests.test_failsafe import FakeClock


def test_pump_runs_for_its_configured_time_then_reads_off():
    clock = FakeClock()
    tracker = PayloadTracker({("pump_a", "on"): 50}, clock)
    tracker.on_result("pump_a on", True)
    state = tracker.snapshot()["pump_a"]
    assert state.running and "ON" in state.text
    clock.now += 6.0                                  # 5 s run time has passed
    state = tracker.snapshot()["pump_a"]
    assert not state.running and state.text == "OFF"


def test_gripper_uses_the_default_run_time():
    clock = FakeClock()
    tracker = PayloadTracker(clock=clock)
    tracker.on_result("gripper_a open", True)
    assert tracker.snapshot()["gripper_a"].running
    clock.now += 3.0                                  # default is 2 s
    assert tracker.snapshot()["gripper_a"].text == "idle (last: open)"


def test_stop_ends_a_run_immediately():
    tracker = PayloadTracker({("pump_b", "on"): 100}, FakeClock())
    tracker.on_result("pump_b on", True)
    tracker.on_result("pump_b off", True)
    assert not tracker.snapshot()["pump_b"].running


def test_failure_is_shown_until_the_next_success():
    tracker = PayloadTracker(clock=FakeClock())
    tracker.on_result("gripper_b close", False, "not connected")
    assert tracker.snapshot()["gripper_b"].failed
    tracker.on_result("gripper_b close", True)
    assert not tracker.snapshot()["gripper_b"].failed


def test_unrelated_labels_are_ignored():
    PayloadTracker().on_result("heartbeat", True)     # must not raise