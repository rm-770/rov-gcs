import pytest

from gcs.video.receiver import LatencyEstimator, LatestSlot
from tether import video


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def packets_for(frame_id, size=3000, chunk=1000):
    data = bytes(range(256)) * (size // 256) + bytes(size % 256)
    raw = video.packetize(2, frame_id, 123, data, chunk)
    return data, [video.parse_packet(p) for p in raw]


def test_packets_round_trip_into_the_original_frame():
    data, packets = packets_for(7)
    assert len(packets) == 3
    reassembler = video.FrameReassembler()
    done = None
    for packet in packets:
        done = reassembler.add(packet) or done
    assert done.jpeg == data and done.frame_id == 7 and done.timestamp_us == 123


def test_out_of_order_packets_still_reassemble():
    data, packets = packets_for(1)
    reassembler = video.FrameReassembler()
    done = None
    for packet in reversed(packets):
        done = reassembler.add(packet) or done
    assert done.jpeg == data


def test_a_newer_frame_abandons_an_incomplete_one():
    _, old = packets_for(1)
    data, new = packets_for(2)
    reassembler = video.FrameReassembler()
    reassembler.add(old[0])                      # chunks 1 and 2 are "lost"
    done = None
    for packet in new:
        done = reassembler.add(packet) or done
    assert done.jpeg == data
    assert reassembler.incomplete == 1


def test_late_and_duplicate_packets_are_ignored():
    _, old = packets_for(1)
    _, new = packets_for(2)
    reassembler = video.FrameReassembler()
    for packet in new:
        reassembler.add(packet)
    assert reassembler.add(old[0]) is None       # frame 1 is older than the one we finished
    assert reassembler.add(new[0]) is None       # duplicate of a finished frame


def test_streamer_restart_is_accepted_after_a_pause():
    clock = FakeClock()
    reassembler = video.FrameReassembler(clock=clock, restart_after=1.0)
    for packet in packets_for(5000)[1]:
        reassembler.add(packet)
    clock.now += 2.0                              # silence, then the frame ids start from 0
    done = None
    for packet in packets_for(0)[1]:
        done = reassembler.add(packet) or done
    assert done is not None and done.frame_id == 0


def test_garbage_datagrams_are_rejected():
    assert video.parse_packet(b"hello") is None
    assert video.parse_packet(bytes(40)) is None          # wrong magic number


def test_slot_keeps_only_the_newest_and_counts_drops():
    slot = LatestSlot()
    slot.put("one")
    slot.put("two")
    assert slot.get(0.01) == "two"
    assert slot.dropped == 1
    assert slot.get(0.01) is None                         # empty: times out


def test_latency_is_delay_above_the_best_case():
    estimator = LatencyEstimator()
    for i in range(10):
        estimator.update(100.0 + i, 105.0 + i)            # steady 5 s offset (clock error)
    assert estimator.update(110.0, 115.1) == pytest.approx(100.0, abs=1.0)