import pytest


def setup(c):
    c.general.safeToEdit.return_value = 1
    c.transport.isPlaying.return_value = 0
    c.transport.isRecording.return_value = 0
    c.mixer.trackCount.return_value = 5
    c.mixer.getTrackName.side_effect = {0: "Master", 1: "Texture", 2: "FX", 3: "Bus"}.get
    active = {(1, 0), (2, 0), (3, 0)}
    gains = dict.fromkeys(active, .8)
    c.mixer.getRouteSendActive.side_effect = lambda i, j: (i, j) in active
    c.mixer.getRouteToLevel.side_effect = lambda i, j: gains.get((i, j), .8)

    def route(i, j, on, _):
        if on:
            active.add((i, j))
        else:
            active.discard((i, j))

    c.mixer.setRouteTo.side_effect = route
    c.mixer.setRouteToLevel.side_effect = lambda i, j, val: gains.__setitem__((i, j), val)
    return active, gains, {"source": 1, "destination": 2, "source_name": "Texture",
                           "destination_name": "FX", "enabled": True, "level": .4}


def test_parallel_send_does_not_touch_master_or_other_edges(controller):
    active, gains, args = setup(controller)
    run = controller.guarded_parallel_send
    p = run(args)
    assert p["before"] == (False, None)
    assert p["status"] == "preview"
    controller.mixer.setRouteTo.assert_not_called()
    c = run({**args, "preview_token": p["preview_token"]})
    assert c["status"] == "verified" and c["observed"] == (True, .4)
    assert active == {(1, 0), (2, 0), (3, 0), (1, 2)}
    assert [gains[k] for k in ((1, 0), (2, 0))] == [.8, .8]
    controller.mixer.setRouteTo.assert_called_once_with(1, 2, 1, True)
    controller.mixer.setRouteToLevel.assert_called_once_with(1, 2, .4)
    off = {**args, "enabled": False, "level": None}
    p = run(off)
    c = run({**off, "preview_token": p["preview_token"]})
    assert c["observed"] == (False, None) and (1, 2) not in active


@pytest.mark.parametrize("obstacle, error", [
    ("cycle", "feedback"), ("dry", "Master"), ("rename", "names"),
    ("expired", "expired"), ("reload", "missing"), ("level", "nonzero"), ("old", "API 36"),
])
def test_rejects_unsafe_routes_before_any_write(controller, obstacle, error):
    active, _, args = setup(controller)
    run = controller.guarded_parallel_send
    p = run(args)
    if obstacle == "cycle":
        active.update({(2, 3), (3, 1)})
    elif obstacle == "dry":
        active.remove((1, 0))
    elif obstacle == "rename":
        controller.mixer.getTrackName.side_effect = lambda _: "Wrong"
    elif obstacle == "expired":
        controller.time = type("Late", (), {"monotonic_ns": lambda: 10**30})
    elif obstacle == "reload":
        controller.OnProjectLoad(0)
    elif obstacle == "level":
        args["level"] = 0
    else:
        controller.mixer.getRouteToLevel = None
    with pytest.raises(ValueError, match=error):
        run({**args, "preview_token": p["preview_token"]})
    controller.mixer.setRouteTo.assert_not_called()
    controller.mixer.setRouteToLevel.assert_not_called()


def test_cannot_claim_level_change_without_native_readback(controller):
    active, _, args = setup(controller)
    controller.mixer.setRouteToLevel.side_effect = None
    p = controller.guarded_parallel_send(args)
    r = controller.guarded_parallel_send({**args, "preview_token": p["preview_token"]})
    assert r["status"] == "rollback_verified"
    assert active == {(1, 0), (2, 0), (3, 0)}


def test_explicit_zero_sidechain_preserves_master_edges(controller):
    active, gains, args = setup(controller)
    active.remove((1, 0))  # The source can be used only for modulation.
    args["level"] = 0.0
    run = controller.guarded_parallel_send
    p = run(args, sidechain=True)
    assert p["direct_master_levels"] == (None, .8)
    results = []

    def route(i, j, on, _):
        results.append(gains[i, j])
        active.add((i, j))

    controller.mixer.setRouteTo.side_effect = route
    q = run({**args, "preview_token": p["preview_token"]}, sidechain=True)
    assert q["observed"] == (True, 0)
    assert results == [0.0] and (1, 0) not in active


def test_sidechain_will_not_convert_or_disable_audible_send(controller):
    active, gains, args = setup(controller)
    active.add((1, 2))
    gains[1, 2] = .1
    for enabled, gain in ((True, 0.0), (False, None)):
        with pytest.raises(ValueError, match="existing audible"):
            controller.guarded_parallel_send(
                {**args, "enabled": enabled, "level": gain}, sidechain=True,
            )
    controller.mixer.setRouteTo.assert_not_called()


def test_sidechain_does_not_activate_without_confirmed_zero(controller):
    active, _, args = setup(controller)
    controller.mixer.setRouteToLevel.side_effect = None
    args["level"] = 0.0
    run = controller.guarded_parallel_send
    p = run(args, sidechain=True)
    result = run({**args, "preview_token": p["preview_token"]}, sidechain=True)
    assert result["status"] == "rollback_verified" and (1, 2) not in active
    controller.mixer.setRouteTo.assert_not_called()
