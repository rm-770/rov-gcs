from gcs.vehicle.failsafe import FailsafeMonitor


class FakeClock:
    """A clock we move by hand, so tests never sleep."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_no_heartbeat_yet_is_a_failsafe():
    clock = FakeClock()
    assert FailsafeMonitor(0.5, 3.0, clock).reason() == "no heartbeat from vehicle"


def test_healthy_when_both_are_fresh():
    clock = FakeClock()
    monitor = FailsafeMonitor(0.5, 3.0, clock)
    monitor.note_heartbeat()
    assert monitor.reason() is None


def test_input_timeout_triggers_and_recovers():
    clock = FakeClock()
    monitor = FailsafeMonitor(0.5, 3.0, clock)
    monitor.note_heartbeat()
    clock.now += 0.6
    assert monitor.reason() == "operator input lost"
    monitor.note_input()
    assert monitor.reason() is None


def test_heartbeat_timeout_triggers():
    clock = FakeClock()
    monitor = FailsafeMonitor(10.0, 3.0, clock)
    monitor.note_heartbeat()
    clock.now += 3.5
    assert monitor.reason() == "no heartbeat from vehicle"


def test_link_loss_is_reported_before_input_loss():
    clock = FakeClock()
    monitor = FailsafeMonitor(0.5, 3.0, clock)
    monitor.note_heartbeat()
    clock.now += 5.0              # both have now timed out
    assert monitor.reason() == "no heartbeat from vehicle"