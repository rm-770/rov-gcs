from tether import mnflty as proto


def parse(data):
    return proto.FrameParser().feed(data)


def test_crc8_known_value():
    assert proto.crc8(b"123456789") == 0xF4       # the standard check value for this CRC


def test_round_trip():
    frame = proto.make_command(7, 1, 2, 30)
    assert parse(proto.encode(frame)) == [frame]


def test_garbage_before_a_frame_is_skipped():
    frame = proto.make_heartbeat(3)
    assert parse(b"\x00\xff\x12" + proto.encode(frame)) == [frame]


def test_frame_split_across_reads_is_reassembled():
    parser = proto.FrameParser()
    frame = proto.make_command(9, 3, 4, 50)
    found = []
    for byte in proto.encode(frame):              # feed one byte at a time
        found += parser.feed(bytes([byte]))
    assert found == [frame]


def test_two_frames_in_one_read():
    a, b = proto.make_heartbeat(1), proto.make_pong(2, 1)
    assert parse(proto.encode(a) + proto.encode(b)) == [a, b]


def test_bad_crc_is_dropped_and_the_next_frame_still_parses():
    parser = proto.FrameParser()
    bad = bytearray(proto.encode(proto.make_command(1, 1, 1)))
    bad[-1] ^= 0xFF                                # corrupt the CRC
    good = proto.make_heartbeat(5)
    assert parser.feed(bytes(bad) + proto.encode(good)) == [good]
    assert parser.bad_frames >= 1


def test_impossible_length_is_rejected():
    good = proto.make_heartbeat(2)
    assert parse(bytes([proto.START, 200]) + proto.encode(good)) == [good]


def test_lookup_validates_payload_and_action():
    assert proto.lookup("pump_a", "on") == (3, 4)
    for payload, action in [("gripper_a", "on"), ("nope", "open"), ("pump_a", "open")]:
        try:
            proto.lookup(payload, action)
        except ValueError:
            continue
        raise AssertionError(f"{payload} {action} should have been refused")


def test_run_time_uses_default_when_arg_is_zero():
    assert proto.run_time_s(1, 0) == 2.0
    assert proto.run_time_s(3, 50) == 5.0


def test_describe_is_readable():
    text = proto.describe(proto.make_command(4, 1, 1, 0))
    assert "gripper_a" in text and "open" in text