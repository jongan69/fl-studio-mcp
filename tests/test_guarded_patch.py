import pytest


def setup(controller):
    controller.channels.channelCount.return_value = 3
    controller.mixer.trackCount.return_value = 10
    controller.transport.isPlaying.return_value = 0
    controller.transport.isRecording.return_value = 0
    controller.general.safeToEdit.return_value = 1
    controller.general.getProjectTitle.return_value = "Audio Lab"
    controller.plugins.isValid.return_value = 1
    controller.plugins.getPluginName.side_effect = lambda i, s, user, g: (
        "Lead bus" if user else "Sytrus"
    )
    controller.plugins.getParamCount.return_value = 40
    controller.plugins.getParamName.side_effect = lambda p, *_: {4: "Cutoff", 7: "Modulation"}[p]
    levels = {4: .5, 7: .25}
    controller.plugins.getParamValue.side_effect = lambda p, *_: levels[p]

    def set_level(v, p, *_):
        levels[p] = v

    controller.plugins.setParamValue.side_effect = set_level
    params = {"index": 1, "plugin_name": "Sytrus", "edits": [
        {"param_index": 4, "param_name": "Cutoff", "value": .625},
        {"param_index": 7, "param_name": "Modulation", "value": .75},
    ]}
    return levels, params


def test_review_commit_and_reject_reuse(controller):
    levels, args = setup(controller)
    run = controller.guarded_plugin_edit
    p = run(args)
    assert p["status"] == "preview" and levels == {4: .5, 7: .25}
    controller.plugins.setParamValue.assert_not_called()
    args["preview_token"] = p["preview_token"]
    applied = run(args)
    assert applied["status"] == "verified" and applied["observed"] == [.625, .75]
    controller.plugins.setParamValue.assert_called_with(
        .75, 7, 1, -1, controller.midi.PIM_None, True
    )
    with pytest.raises(ValueError, match="already used"):
        run(args)


@pytest.mark.parametrize("condition", ["session", "value", "requested", "playing", "wrong_plugin"])
def test_stale_or_misdirected_preview_cannot_write(controller, condition):
    levels, args = setup(controller)
    run = controller.guarded_plugin_edit
    args["preview_token"] = run(args)["preview_token"]
    if condition == "session":
        controller.OnProjectLoad(0)
    elif condition == "value":
        levels[4] = .4
    elif condition == "requested":
        args["edits"][0]["value"] = .25
    elif condition == "playing":
        controller.transport.isPlaying.return_value = 1
    else:
        controller.plugins.getPluginName.side_effect = None
        controller.plugins.getPluginName.return_value = "3x Osc"
    with pytest.raises(ValueError):
        run(args)
    controller.plugins.setParamValue.assert_not_called()


def test_quantized_value_causes_verified_rollback(controller):
    levels, args = setup(controller)

    def set_level(v, p, *_):
        levels[p] = .7 if v == .75 else v

    controller.plugins.setParamValue.side_effect = set_level
    run = controller.guarded_plugin_edit
    args["preview_token"] = run(args)["preview_token"]
    out = run(args)
    assert out["status"] == "rollback_verified" and out["observed"] == [.5, .25]
    assert levels == {4: .5, 7: .25}


def test_unable_to_restore_is_reported_unknown(controller):
    levels, args = setup(controller)
    run = controller.guarded_plugin_edit
    args["preview_token"] = run(args)["preview_token"]
    controller.plugins.setParamValue.side_effect = RuntimeError("device unavailable")
    out = run(args)
    assert out["status"] == "outcome_unknown" and out["error"] and out["observed"] is None
    assert levels == {4: .5, 7: .25}


def test_effect_slot_and_lookups_use_native_global_mapping(controller):
    _, args = setup(controller)
    run = controller.guarded_plugin_edit
    args["slot_index"] = 3
    args["preview_token"] = run(args)["preview_token"]
    assert run(args)["status"] == "verified"
    controller.plugins.getPluginName.assert_any_call(1, 3, False, True)
    controller.plugins.setParamValue.assert_called_with(
        .75, 7, 1, 3, controller.midi.PIM_None, True
    )


def test_mcp_filtered_controls_and_patch_tool(controller, monkeypatch):
    import asyncio

    from fastmcp import Client, FastMCP

    from fl_studio_mcp.tools.plugins import register_plugin_tools

    levels, _ = setup(controller)

    class Bridge:
        def send_command(self, action, params):
            if action == "plugins.getParams":
                return {"params": [
                    {"index": 4, "name": "Cutoff", "value": levels[4]},
                    {"index": 7, "name": "Modulation", "value": levels[7]},
                ]}
            return controller.dispatch_command(action, params)

    monkeypatch.setattr("fl_studio_mcp.utils.connection.get_connection", Bridge)
    mcp = FastMCP("Native patch bridge test")
    register_plugin_tools(mcp)

    async def check():
        async with Client(mcp) as cli:
            r = await cli.call_tool("fl_find_plugin_controls", {
                "plugin_index": 1, "query": "cutoff", "limit": 1,
            })
            assert [(p["index"], p["name"]) for p in r.data["results"]] == [(4, "Cutoff")]
            a = {"plugin_index": 1, "plugin_name": "Sytrus", "edits": [
                {"param_index": 4, "param_name": "Cutoff", "value": .625},
            ]}
            p = await cli.call_tool("fl_edit_loaded_patch", a)
            r = await cli.call_tool(
                "fl_edit_loaded_patch", {**a, "preview_token": p.data["preview_token"]}
            )
            assert r.data["status"] == "verified" and levels[4] == .625

    asyncio.run(check())
