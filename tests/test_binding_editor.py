import pytest

from gcs.input.binding_editor import BindingEditor
from gcs.input.mapping import Mapping


def sample():
    return {
        "name": "p",
        "default_deadzone": 0.1,
        "axes": {"axis_1": {"action": "surge", "invert": True}},
        "buttons": {"button_6": "arm", "key_f1": "arm"},
    }


def test_unchanged_editor_reproduces_the_profile():
    assert BindingEditor(sample()).to_dict() == sample()


def test_rebinding_an_axis_keeps_its_options():
    editor = BindingEditor(sample())
    editor.bind("surge", "axis_3", "axis")
    (entry,) = editor.inputs_for("surge")
    assert entry.raw == "axis_3" and entry.invert


def test_axis_resting_at_minus_one_becomes_a_trigger():
    editor = BindingEditor(sample())
    editor.bind("tilt_up", "axis_5", "axis", rest_value=-1.0)
    assert editor.to_dict()["axes"]["axis_5"]["trigger"] is True


def test_wrong_kind_of_input_is_refused():
    with pytest.raises(ValueError):
        BindingEditor(sample()).bind("surge", "key_w", "button")


def test_button_action_can_have_several_inputs():
    editor = BindingEditor(sample())
    editor.bind("arm", "button_9", "button")
    assert {e.raw for e in editor.inputs_for("arm")} == {"button_6", "key_f1", "button_9"}


def test_two_actions_on_one_input_is_a_conflict_and_blocks_saving():
    editor = BindingEditor(sample())
    editor.bind("disarm", "button_6", "button")
    assert editor.conflicts() == {"button_6": ("arm", "disarm")}
    assert "button_6" in editor.warnings()[0]
    with pytest.raises(ValueError):
        editor.to_dict()


def test_clearing_one_side_resolves_the_conflict():
    editor = BindingEditor(sample())
    editor.bind("disarm", "button_6", "button")
    editor.unbind("disarm")
    assert editor.conflicts() == {}


def test_edited_profile_loads_as_a_mapping():
    editor = BindingEditor(sample())
    editor.bind("heave", "axis_3", "axis")
    editor.set_invert("heave", True)
    assert Mapping.from_dict(editor.to_dict()).axes["axis_3"].invert is True


def test_dirty_flag_tracks_unsaved_changes():
    editor = BindingEditor(sample())
    assert not editor.dirty
    editor.unbind("arm")
    assert editor.dirty
    editor.mark_saved()
    assert not editor.dirty


def test_extra_actions_from_the_profile_are_listed():
    data = sample()
    data["buttons"]["button_3"] = "camera_toggle"
    assert "camera_toggle" in BindingEditor(data).actions()