import pytest

from gcs.input.learn import LearnDetector


def test_button_press_is_detected():
    detector = LearnDetector("button")
    assert detector.feed({}, {"button_0": False}) is None       # first reading = baseline
    result = detector.feed({}, {"button_0": True})
    assert (result.raw, result.kind) == ("button_0", "button")


def test_button_held_at_the_start_is_ignored_until_released():
    detector = LearnDetector("button")
    assert detector.feed({}, {"key_enter": True}) is None
    assert detector.feed({}, {"key_enter": True}) is None
    assert detector.feed({}, {"key_enter": False}) is None
    assert detector.feed({}, {"key_enter": True}).raw == "key_enter"


def test_axis_must_move_far_enough():
    detector = LearnDetector("axis")
    detector.feed({"axis_0": 0.02, "axis_1": 0.0}, {})
    assert detector.feed({"axis_0": 0.1, "axis_1": 0.0}, {}) is None   # drift, not a move
    assert detector.feed({"axis_0": 0.9, "axis_1": 0.0}, {}).raw == "axis_0"


def test_trigger_reports_its_resting_value():
    detector = LearnDetector("axis")
    detector.feed({"axis_5": -1.0}, {})
    result = detector.feed({"axis_5": 0.5}, {})
    assert result.raw == "axis_5" and result.rest_value == pytest.approx(-1.0)


def test_each_mode_ignores_the_other_kind():
    axes = LearnDetector("axis")
    axes.feed({"axis_0": 0.0}, {"button_0": False})
    assert axes.feed({"axis_0": 0.0}, {"button_0": True}) is None
    buttons = LearnDetector("button")
    buttons.feed({"axis_0": 0.0}, {})
    assert buttons.feed({"axis_0": 1.0}, {}) is None


def test_invalid_mode_is_rejected():
    with pytest.raises(ValueError):
        LearnDetector("hat")