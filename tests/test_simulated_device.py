from bottomside.simulated_device import SimulatedDevice
from tether import mnflty as proto


def exchange(device, frame):
    device.write(proto.encode(frame))
    return proto.FrameParser().feed(device.read())[0]


def test_valid_command_is_acknowledged():
    reply = exchange(SimulatedDevice(), proto.make_command(3, 1, 1, 0))
    assert reply == proto.make_ack(3, 1, 1)


def test_unknown_payload_and_bad_action_are_refused():
    device = SimulatedDevice()
    assert exchange(device, proto.make_command(1, 9, 1, 0)) == proto.make_nack(
        1, proto.E_UNKNOWN_PAYLOAD)
    assert exchange(device, proto.make_command(2, 1, 4, 0)) == proto.make_nack(
        2, proto.E_BAD_ACTION)                     # a gripper cannot be switched "on"


def test_heartbeat_reports_busy_while_running():
    device = SimulatedDevice()
    assert exchange(device, proto.make_heartbeat(1)).data == bytes([0])
    exchange(device, proto.make_command(2, 3, 4, 50))       # pump A on for 5 s
    assert exchange(device, proto.make_heartbeat(3)).data == bytes([proto.FLAG_BUSY])