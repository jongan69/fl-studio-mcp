import asyncio
from unittest.mock import create_autospec

import pytest
from fastmcp import Client, FastMCP

from fl_studio_mcp.tools.arrangement import register_arrangement_tools
from fl_studio_mcp.tools.transport import register_transport_tools


@pytest.mark.parametrize(("slot", "use_global", "expected"), [(-1, False, False), (2, False, True)])
def test_plugin_api_preserves_global_index(controller, slot, use_global, expected):
    # Intentionally match Image-Line's API rather than loose mocks or older stubs.
    def name(index, slotIndex=-1, userName=False, useGlobalIndex=False):
        return "wrong alias" if userName else "Fruity Balance"

    def color(index, slotIndex=-1, flag=0, paramIndex=0, useGlobalIndex=False):
        return 0x231456

    controller.midi.GC_BackgroundColor = 7
    c = controller.plugins
    c.getPluginName = create_autospec(name, side_effect=name)
    c.getColor = create_autospec(color, side_effect=color)
    args = {"index": 8, "slot_index": slot, "use_global": use_global}
    assert controller.dispatch_command("plugins.getName", args) == {"name": "Fruity Balance"}
    assert controller.dispatch_command("plugins.getColor", args) == {"color": "0x231456"}
    for direction in ("next", "prev"):
        assert controller.dispatch_command("plugins." + direction + "Preset", args) == {
            "plugin_name": "Fruity Balance"
        }
        getattr(c, direction + "Preset").assert_called_once_with(8, slot, expected)
    assert c.getPluginName.call_count == 3
    c.getPluginName.assert_called_with(8, slot, False, expected)
    c.getColor.assert_called_once_with(8, slot, 7, useGlobalIndex=expected)


def test_transport_bpm_matches_dedicated_tempo_command(controller):
    controller.mixer.getCurrentTempo.return_value = 126750
    controller.transport.getLoopMode.return_value = 1
    controller.transport.isPlaying.return_value = 1
    controller.transport.isRecording.return_value = 0
    controller.transport.getSongPosHint.return_value = "1:02"
    status = controller.dispatch_command("transport.getStatus", {})
    assert status == {
        "is_playing": True, "is_recording": False, "position": "1:02",
        "loop_mode": "song", "tempo": 126.75,
    }
    assert status["tempo"] == controller.dispatch_command("transport.getTempo", {})["bpm"]


def test_live_metadata_preview_and_readback(controller):
    p = controller.patterns
    p.patternMax.return_value = 7
    p.isPatternDefault.side_effect = lambda i: i != 7
    p.getPatternName.return_value = "Existing"
    p.getPatternColor.return_value = -1
    sample = {"index": 7, "name": "Refrain", "r": 200, "g": 12, "b": 4}
    listed = controller.dispatch_command("patterns.getAll", {})
    assert listed == {"patterns": [{"index": 7, "name": "Existing", "color": "#ffffff"}]}
    r = controller.dispatch_command("patterns.set", sample)
    assert r["status"] == "preview" and r["desired"]["color"] == "#c80c04"
    assert r["before"] == {"name": "Existing", "color": "#ffffff"}
    p.setPatternName.assert_not_called()
    p.setPatternColor.assert_not_called()

    controller.general.safeToEdit.return_value = 1
    controller.transport.isPlaying.return_value = 0
    controller.transport.isRecording.return_value = 0
    p.getPatternName.side_effect = ["Existing", "Refrain"]
    p.getPatternColor.side_effect = [-1, 0xc80c04]
    r = controller.dispatch_command("patterns.set", {**sample, "dry_run": False})
    assert r["status"] == "applied" and r["name"] == "Refrain"
    p.setPatternName.assert_called_once_with(7, "Refrain")
    p.setPatternColor.assert_called_once_with(7, 0xc80c04)


def test_playlist_names_list_ignores_default_and_write_requires_readback(controller):
    p = controller.playlist
    p.trackCount.return_value = 2
    p.getTrackName.side_effect = ["Track 1", "Kick", "Track 1", "Track 1"]
    p.getTrackColor.return_value = 0x111111
    assert controller.dispatch_command("playlist.getTracks", {}) == {
        "tracks": [{"index": 2, "name": "Kick", "color": "#111111"}],
    }
    controller.general.safeToEdit.return_value = 1
    controller.transport.isPlaying.return_value = 0
    controller.transport.isRecording.return_value = 0
    r = controller.dispatch_command("playlist.setTrack", {
        "index": 1, "name": "Original stems", "r": 12, "g": 214, "b": 8, "dry_run": False,
    })
    assert "readback differs" in r["error"]
    assert r["observed"]["name"] == "Track 1"
    p.setTrackName.assert_called_once_with(1, "Original stems")
    p.setTrackColor.assert_called_once_with(1, 0x0cd608)


@pytest.mark.parametrize("bad", [
    {"index": 0}, {"index": 3}, {"index": True}, {"r": False}, {"g": 256},
    {"b": -1}, {"name": " "}, {"name": "new\nline"}, {"dry_run": "false"},
])
def test_invalid_playlist_write_never_reaches_setters(controller, bad):
    controller.playlist.trackCount.return_value = 2
    fields = {"index": 1, "name": "Guide", "r": 12, "g": 0, "b": 8, "dry_run": False}
    with pytest.raises(ValueError):
        controller.dispatch_command("playlist.setTrack", {**fields, **bad})
    controller.playlist.setTrackName.assert_not_called()
    controller.playlist.setTrackColor.assert_not_called()


def test_running_transport_blocks_mutation(controller):
    p = controller.playlist
    p.trackCount.return_value = 1
    p.getTrackName.return_value = "Track 1"
    p.getTrackColor.return_value = 0
    controller.general.safeToEdit.return_value = 1
    controller.transport.isPlaying.return_value = 1
    with pytest.raises(ValueError, match="Stop playback"):
        controller.dispatch_command("playlist.setTrack", {
            "index": 1, "name": "Guide", "r": 12, "g": 0, "b": 8, "dry_run": False,
        })
    p.setTrackName.assert_not_called()
    p.setTrackColor.assert_not_called()


def test_mcp_arrangement_and_transport_call_mocked_controller(controller, monkeypatch):
    controller.mixer.getCurrentTempo.return_value = 126750
    controller.transport.getLoopMode.return_value = 0
    controller.transport.isPlaying.return_value = 0
    controller.transport.isRecording.return_value = 0
    controller.transport.getSongPosHint.return_value = "0:00"
    controller.playlist.trackCount.return_value = 5
    controller.playlist.getTrackName.return_value = "Track 5"
    controller.playlist.getTrackColor.return_value = 0

    class Bridge:
        def send_command(self, method, args=None):
            return {"success": True, **controller.dispatch_command(method, args or {})}

    monkeypatch.setattr("fl_studio_mcp.utils.connection.get_connection", Bridge)

    test_mcp = FastMCP("Offline FL signature fixture")
    register_arrangement_tools(test_mcp)
    register_transport_tools(test_mcp)

    async def probe():
        async with Client(test_mcp) as client:
            registered = {t.name for t in await client.list_tools()}
            assert {"fl_get_patterns", "fl_get_playlist_tracks", "fl_set_pattern"} <= registered
            r = await client.call_tool("fl_get_transport_status", {})
            assert r.data["tempo"] == 126.75
            r = await client.call_tool(
                "fl_set_playlist_track",
                {"track": 5, "name": "Stem", "red": 1, "green": 2, "blue": 3},
            )
            assert r.data["status"] == "preview"
            assert r.data["desired"]["color"] == "#010203"
            controller.playlist.setTrackName.assert_not_called()

    asyncio.run(probe())
