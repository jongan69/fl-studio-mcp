import pytest


def setup(c):
    c.mixer.trackCount.return_value = 8
    c.mixer.getSlotCount.return_value = 15
    c.mixer.getTrackName.return_value = "Send FX"
    c.plugins.isValid.side_effect = lambda track, slot: track == 3 and slot == 11
    c.plugins.getPluginName.side_effect = lambda _, __, user=False: (
        "Room" if user else "Fruity Convolver"
    )
    c.plugins.getParamCount.return_value = 16
    c.mixer.getPluginMixLevel.return_value = .75
    c.mixer.getPluginMuteState.return_value = 1
    c.general.safeToEdit.return_value = True
    c.general.getProjectTitle.return_value = "Scratch"
    c.transport.isPlaying.return_value = False
    c.transport.isRecording.return_value = False

    def write(_track, _slot, value, _pickup):
        c.mixer.getPluginMixLevel.return_value = value

    c.mixer.setPluginMixLevel.side_effect = write
    return {"track": 3, "slot_index": 11, "track_name": "Send FX",
            "plugin_name": "Fruity Convolver", "mix": .25}


def test_inventory_and_exact_commit_for_dynamic_slot(controller):
    args = setup(controller)
    slots = controller.inspect_effect_slots(args)
    assert slots["slot_count"] == 15
    assert slots["loaded"] == [{"slot_index": 11, "plugin": "Fruity Convolver",
                                "instance_name": "Room", "mix": .75, "enabled": True}]
    preview = controller.guarded_effect_mix(args)
    controller.mixer.setPluginMixLevel.assert_not_called()
    args["preview_token"] = preview["preview_token"]
    pending = controller.guarded_effect_mix(args)
    assert pending["status"] == "pending_readback"
    assert controller.effect_mix_status(pending)["status"] == "pending_readback"
    age(controller, 50_000_000)
    result = controller.effect_mix_status(pending)
    assert result["status"] == "verified" and result["observed"] == .25
    assert controller.inspect_effect_slots(args)["loaded"][0]["mix"] == .25
    controller.mixer.setPluginMixLevel.assert_called_once_with(3, 11, .25,
                                                               controller.midi.PIM_None)
    with pytest.raises(ValueError, match="already used"):
        controller.guarded_effect_mix(args)


@pytest.mark.parametrize("altered", ["project", "playing", "renamed", "level", "layout"])
def test_never_writes_after_preview_changes(controller, altered):
    args = setup(controller)
    args["preview_token"] = controller.guarded_effect_mix(args)["preview_token"]
    if altered == "project":
        controller.OnProjectLoad(0)
    elif altered == "playing":
        controller.transport.isPlaying.return_value = True
    elif altered == "renamed":
        controller.mixer.getTrackName.return_value = "New insert"
    elif altered == "level":
        controller.mixer.getPluginMixLevel.return_value = .85
    elif altered == "layout":
        controller.mixer.getSlotCount.return_value = 10
    with pytest.raises(ValueError):
        controller.guarded_effect_mix(args)
    controller.mixer.setPluginMixLevel.assert_not_called()


def age(controller, elapsed):
    stamp = controller.EFFECT_MIX_PENDING[1]
    controller.time = type("Elapsed", (), {"monotonic_ns": lambda: stamp + elapsed})


def test_preserves_unexpected_third_state_instead_of_clobbering_it(controller):
    args = setup(controller)
    args["preview_token"] = controller.guarded_effect_mix(args)["preview_token"]

    def write(_track, _slot, value, _pickup):
        controller.mixer.getPluginMixLevel.return_value = value if value == .75 else .5

    controller.mixer.setPluginMixLevel.side_effect = write
    pending = controller.guarded_effect_mix(args)
    age(controller, 700_000_000)
    result = controller.effect_mix_status(pending)
    assert result["status"] == "outcome_unknown" and result["observed"] == .5
    assert controller.mixer.setPluginMixLevel.call_count == 1


def test_no_change_is_not_reported_as_verified(controller):
    args = setup(controller)
    args["preview_token"] = controller.guarded_effect_mix(args)["preview_token"]
    controller.mixer.setPluginMixLevel.side_effect = None
    pending = controller.guarded_effect_mix(args)
    age(controller, 700_000_000)
    result = controller.effect_mix_status(pending)
    assert result["status"] == "unchanged_readback" and result["observed"] == .75
    assert controller.mixer.setPluginMixLevel.call_count == 1


def test_old_build_uses_legacy_slot_count_and_does_not_invent_enabled(controller):
    args = setup(controller)
    del controller.mixer.getSlotCount
    del controller.mixer.getPluginMuteState
    controller.plugins.isValid.side_effect = lambda _track, slot: slot == 1
    slots = controller.inspect_effect_slots(args)
    assert slots["slot_count"] == 10 and not slots["slot_count_reported_by_host"]
    assert slots["loaded"][0]["enabled"] is None
