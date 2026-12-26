# name=FL Studio MCP Controller
# url=https://github.com/karl-andres/fl-studio-mcp
# supportedDevices=FL Studio MCP

"""
FL Studio MIDI Controller Script for MCP Integration.

This script runs inside FL Studio and receives MIDI trigger messages from the
MCP server. When triggered, it reads a command from a JSON file, executes the
corresponding FL Studio API function, and writes the response to another JSON file.

Communication flow:
1. MCP server writes command to mcp_command.json
2. MCP server sends MIDI note 127 (trigger)
3. This script receives the trigger via OnMidiMsg()
4. Script reads command JSON, executes FL Studio API
5. Script writes response to mcp_response.json
6. MCP server reads response
"""

import json
import os
import sys
import time
from pathlib import Path

# FL Studio API modules (available when running inside FL Studio)
import channels
import general
import midi
import mixer
import patterns
import playlist
import plugins
import transport


def _get_script_dir() -> Path:
    """Get the script directory path.

    FL Studio's Python environment doesn't support __file__, so we construct
    the path based on the platform's standard FL Studio settings location.
    """
    if sys.platform == "darwin":
        # macOS
        base = Path.home() / "Documents" / "Image-Line" / "FL Studio" / "Settings"
    elif sys.platform == "win32":
        # Windows
        userprofile = os.environ.get("USERPROFILE", "~")
        base = Path(userprofile) / "Documents" / "Image-Line" / "FL Studio" / "Settings"
    else:
        # Linux (unlikely but handle it)
        base = Path.home() / "Documents" / "Image-Line" / "FL Studio" / "Settings"

    return base / "Hardware" / "FLStudioMCP"


# File paths for JSON communication
SCRIPT_DIR = _get_script_dir()
COMMAND_FILE = SCRIPT_DIR / "mcp_command.json"
RESPONSE_FILE = SCRIPT_DIR / "mcp_response.json"

# MIDI trigger note
TRIGGER_NOTE = 127
PROJECT_SESSION = str(time.time_ns())
PLUGIN_PREVIEW = None
SEND_PREVIEW = None
EFFECT_MIX_PREVIEW = None
EFFECT_MIX_PENDING = None


def OnInit():
    """Called when the script is loaded."""
    _advance_project_session()
    print("FL Studio MCP Controller initialized")
    print(f"Command file: {COMMAND_FILE}")
    print(f"Response file: {RESPONSE_FILE}")


def _advance_project_session():
    global PROJECT_SESSION, PLUGIN_PREVIEW, SEND_PREVIEW, EFFECT_MIX_PREVIEW, EFFECT_MIX_PENDING
    PROJECT_SESSION = str(time.time_ns())
    PLUGIN_PREVIEW = None
    SEND_PREVIEW = None
    EFFECT_MIX_PREVIEW = None
    EFFECT_MIX_PENDING = None


def OnProjectLoad(status):
    """Invalidate mutation previews on any FL project load phase."""
    _advance_project_session()


def OnDeInit():
    """Called when the script is unloaded."""
    print("FL Studio MCP Controller deinitialized")


def OnMidiMsg(event):
    """Called when a MIDI message is received."""
    # Check for trigger note (Note On, note 127)
    if event.midiId == 0x90 and event.data1 == TRIGGER_NOTE and event.data2 > 0:
        execute_pending_command()
        event.handled = True


def OnIdle():
    """Called periodically when FL Studio is idle."""
    pass  # Required FL Studio API hook; no polling needed


def execute_pending_command():
    """Read command from JSON file, execute it, and write response."""
    response = {"success": False, "error": None}
    request_id = None

    try:
        # Read command file
        if not COMMAND_FILE.exists():
            response["error"] = "No command file found"
            write_response(response)
            return

        command_text = COMMAND_FILE.read_text()
        command = json.loads(command_text)

        request_id = command.get("request_id")
        if request_id and request_id == getattr(execute_pending_command, "last_id", None):
            write_response(execute_pending_command.last_response)
            return
        action = command.get("action", "")
        params = command.get("params", {})

        # Execute command and get result
        result = dispatch_command(action, params)
        response = {"success": not bool(result.get("error")), **result}

    except json.JSONDecodeError as e:
        response["error"] = f"Invalid JSON in command file: {e}"
    except Exception as e:
        response["error"] = f"Error executing command: {e}"

    response["request_id"] = request_id
    if request_id:
        execute_pending_command.last_id = request_id
        execute_pending_command.last_response = response
    write_response(response)


def write_response(response: dict):
    """Write response to JSON file."""
    try:
        # FL 26 embedded Python rejects os.replace. Reader retries partial JSON
        # and accepts only matching request IDs while holding the mailbox lock.
        RESPONSE_FILE.write_text(json.dumps(response), encoding="utf-8")
    except Exception as e:
        print(f"Error writing response: {e}")


def dispatch_command(action: str, params: dict) -> dict:
    """Route command to appropriate handler and return result."""

    if action == "mixer.guardedParallelSend":
        return guarded_parallel_send(params)
    if action == "mixer.guardedSidechain":
        return guarded_parallel_send({**params, "level": 0.0 if params["enabled"] else None},
                                     sidechain=True)
    if action == "mixer.effectSlots":
        return inspect_effect_slots(params)
    if action == "mixer.guardedEffectMix":
        return guarded_effect_mix(params)
    if action == "mixer.effectMixStatus":
        return effect_mix_status(params)
    if action == "plugins.guardedEdit":
        return guarded_plugin_edit(params)
    if action == "channels.guardedGridEdit":
        return guarded_grid_edit(params)
    if action == "patterns.list":
        return {"selected": patterns.patternNumber(), "patterns": [
            {"index": i, "name": patterns.getPatternName(i)}
            for i in range(1, patterns.patternCount() + 1)]}
    if action == "mixer.setRoute":
        src, dst = int(params["source"]), int(params["destination"])
        if src == dst or not (1 <= src < mixer.trackCount() and 0 <= dst < mixer.trackCount()):
            raise ValueError("Invalid route: source must be an insert and differ from destination")
        # Refuse a new edge if it would form a direct or indirect feedback loop.
        pending, visited = ([dst] if params.get("enabled", True) else []), set()
        while pending:
            current = pending.pop()
            if current == src:
                raise ValueError("Routing would create a feedback loop")
            if current in visited:
                continue
            visited.add(current)
            pending.extend(i for i in range(mixer.trackCount())
                           if i != current and mixer.getRouteSendActive(current, i))
        enabled = bool(params.get("enabled", True))
        mixer.setRouteTo(src, dst, int(enabled), True)
        return {"source": src, "destination": dst,
                "enabled": bool(mixer.getRouteSendActive(src, dst))}
    # Local, documented API additions for the Cold Truth rebuild.
    if action == "transport.getTempo":
        return {"bpm": mixer.getCurrentTempo() / 1000.0}
    if action == "transport.setTempo":
        bpm = float(params["bpm"])
        if not 40 <= bpm <= 240:
            raise ValueError("Tempo must be between 40 and 240 BPM")
        mixer.setCurrentTempo(round(bpm * 1000))
        return {"bpm": mixer.getCurrentTempo() / 1000.0}
    if action == "patterns.prepare":
        index = int(params["index"])
        if not 1 <= index <= 128:
            raise ValueError("Pattern index out of setup range")
        patterns.jumpToPattern(index)
        patterns.setPatternName(index, str(params["name"]))
        return {"index": patterns.patternNumber(), "name": patterns.getPatternName(index)}
    if action == "patterns.select":
        patterns.jumpToPattern(int(params["index"]))
        return {"index": patterns.patternNumber(), "name": patterns.getPatternName(patterns.patternNumber())}
    if action == "mixer.setupRebuildRouting":
        if channels.getChannelName(0, True) != "KICK - HOUSE ANCHOR":
            raise ValueError("Dedicated rebuild template required")
        routes = [(i, 13) for i in [1,2,3,4]] + [(i, 14) for i in [5,6,9,10,11,12]] + [(i, 15) for i in [7,8]]
        for src, dst in routes:
            mixer.setRouteTo(src, dst, 1, True)
            mixer.setRouteTo(src, 0, 0, True)
        return {"routes": [{"source": src, "bus": dst, "bus_active": mixer.getRouteSendActive(src,dst), "direct_to_master": mixer.getRouteSendActive(src,0)} for src,dst in routes]}
    if action == "channels.showEditor":
        index = int(params["index"])
        channels.showEditor(index, 1, True)
        return {"index": index, "name": channels.getChannelName(index, True)}
    # Transport commands
    if action == "transport.start":
        return handle_transport_start()
    elif action == "transport.stop":
        return handle_transport_stop()
    elif action == "transport.record":
        return handle_transport_record()
    elif action == "transport.getStatus":
        return handle_transport_get_status()
    elif action == "transport.setPosition":
        return handle_transport_set_position(params)
    elif action == "transport.getLength":
        return handle_transport_get_length()
    elif action == "transport.setLoopMode":
        return handle_transport_set_loop_mode(params)
    elif action == "transport.setPlaybackSpeed":
        return handle_transport_set_playback_speed(params)

    # Mixer commands
    elif action == "mixer.getTrackCount":
        return handle_mixer_get_track_count()
    elif action == "mixer.getTrackInfo":
        return handle_mixer_get_track_info(params)
    elif action == "mixer.getAllTracks":
        return handle_mixer_get_all_tracks(params)
    elif action == "mixer.setTrackVolume":
        return handle_mixer_set_track_volume(params)
    elif action == "mixer.setTrackPan":
        return handle_mixer_set_track_pan(params)
    elif action == "mixer.muteTrack":
        return handle_mixer_mute_track(params)
    elif action == "mixer.soloTrack":
        return handle_mixer_solo_track(params)
    elif action == "mixer.armTrack":
        return handle_mixer_arm_track(params)
    elif action == "mixer.setTrackName":
        return handle_mixer_set_track_name(params)
    elif action == "mixer.setTrackColor":
        return handle_mixer_set_track_color(params)
    elif action == "mixer.setStereoSep":
        return handle_mixer_set_stereo_sep(params)

    # Channel commands
    elif action == "channels.getCount":
        return handle_channels_get_count(params)
    elif action == "channels.getInfo":
        return handle_channels_get_info(params)
    elif action == "channels.getAll":
        return handle_channels_get_all()
    elif action == "channels.getSelected":
        return handle_channels_get_selected()
    elif action == "channels.select":
        return handle_channels_select(params)
    elif action == "channels.selectOne":
        return handle_channels_select_one(params)
    elif action == "channels.triggerNote":
        return handle_channels_trigger_note(params)
    elif action == "channels.setVolume":
        return handle_channels_set_volume(params)
    elif action == "channels.setPan":
        return handle_channels_set_pan(params)
    elif action == "channels.mute":
        return handle_channels_mute(params)
    elif action == "channels.solo":
        return handle_channels_solo(params)
    elif action == "channels.setName":
        return handle_channels_set_name(params)
    elif action == "channels.setColor":
        return handle_channels_set_color(params)
    elif action == "channels.routeToMixer":
        return handle_channels_route_to_mixer(params)

    # Step sequencer commands
    elif action == "channels.getGridBit":
        return handle_channels_get_grid_bit(params)
    elif action == "channels.setGridBit":
        return handle_channels_set_grid_bit(params)
    elif action == "channels.getStepSequence":
        return handle_channels_get_step_sequence(params)
    elif action == "channels.setStepSequence":
        return handle_channels_set_step_sequence(params)

    # Plugin commands
    elif action == "plugins.isValid":
        return handle_plugins_is_valid(params)
    elif action == "plugins.getName":
        return handle_plugins_get_name(params)
    elif action == "plugins.getParamCount":
        return handle_plugins_get_param_count(params)
    elif action == "plugins.getParams":
        return handle_plugins_get_params(params)
    elif action == "plugins.getParamValue":
        return handle_plugins_get_param_value(params)
    elif action == "plugins.setParamValue":
        return handle_plugins_set_param_value(params)
    elif action == "plugins.getPresetCount":
        return handle_plugins_get_preset_count(params)
    elif action == "plugins.nextPreset":
        return handle_plugins_next_preset(params)
    elif action == "plugins.prevPreset":
        return handle_plugins_prev_preset(params)
    elif action == "plugins.getColor":
        return handle_plugins_get_color(params)

    # Pattern and playlist commands
    elif action == "patterns.getAll":
        return handle_patterns_get_all()
    elif action == "patterns.set":
        return handle_patterns_set(params)
    elif action == "playlist.getTracks":
        return handle_playlist_get_tracks()
    elif action == "playlist.setTrack":
        return handle_playlist_set_track(params)

    else:
        return {"error": f"Unknown action: {action}"}


# =============================================================================
# Transport Handlers
# =============================================================================


def handle_transport_start() -> dict:
    """Toggle play/pause."""
    transport.start()
    return {"is_playing": transport.isPlaying() == 1}


def handle_transport_stop() -> dict:
    """Stop playback."""
    transport.stop()
    return {"stopped": True}


def handle_transport_record() -> dict:
    """Toggle recording."""
    transport.record()
    return {"is_recording": transport.isRecording() == 1}


def handle_transport_get_status() -> dict:
    """Get transport status."""
    loop_mode = transport.getLoopMode()
    return {
        "is_playing": transport.isPlaying() == 1,
        "is_recording": transport.isRecording() == 1,
        "position": transport.getSongPosHint(),
        "loop_mode": "song" if loop_mode == 1 else "pattern",
        "tempo": mixer.getCurrentTempo() / 1000,
    }


def handle_transport_set_position(params: dict) -> dict:
    """Set playback position."""
    position = params.get("position", 0)
    mode = params.get("mode", 2)  # Default: seconds
    transport.setSongPos(position, mode)
    return {"position": transport.getSongPosHint()}


def handle_transport_get_length() -> dict:
    """Get song length."""
    return {
        "ticks": transport.getSongLength(3),
        "seconds": transport.getSongLength(2),
        "milliseconds": transport.getSongLength(1),
    }


def handle_transport_set_loop_mode(params: dict) -> dict:
    """Set loop mode."""
    mode = params.get("mode", "pattern")
    current_mode = transport.getLoopMode()
    target_mode = 1 if mode.lower() == "song" else 0

    if current_mode != target_mode:
        transport.setLoopMode()

    return {"mode": mode}


def handle_transport_set_playback_speed(params: dict) -> dict:
    """Set playback speed."""
    speed = params.get("speed", 1.0)
    transport.setPlaybackSpeed(speed)
    return {"speed": speed}


# =============================================================================
# Mixer Handlers
# =============================================================================


def handle_mixer_get_track_count() -> dict:
    """Get number of mixer tracks."""
    return {"count": mixer.trackCount()}


def handle_mixer_get_track_info(params: dict) -> dict:
    """Get info about a mixer track."""
    track = params.get("track", 0)
    return {
        "index": track,
        "name": mixer.getTrackName(track),
        "volume": mixer.getTrackVolume(track),
        "volume_db": mixer.getTrackVolume(track, 1),
        "pan": mixer.getTrackPan(track),
        "stereo_separation": mixer.getTrackStereoSep(track),
        "is_muted": mixer.isTrackMuted(track) == 1,
        "is_solo": mixer.isTrackSolo(track) == 1,
        "is_armed": mixer.isTrackArmed(track) == 1,
        "color": hex(mixer.getTrackColor(track)),
    }


def handle_mixer_get_all_tracks(params: dict) -> dict:
    """Get info about all mixer tracks."""
    include_empty = params.get("include_empty", False)
    tracks = []
    track_count = mixer.trackCount()

    for i in range(track_count):
        name = mixer.getTrackName(i)

        # Skip empty tracks if requested
        if not include_empty and (not name or name.startswith("Insert ")):
            if i != 0:  # Always include master
                continue

        tracks.append({
            "index": i,
            "name": name if name else ("Master" if i == 0 else f"Insert {i}"),
            "volume": mixer.getTrackVolume(i),
            "pan": mixer.getTrackPan(i),
            "is_muted": mixer.isTrackMuted(i) == 1,
            "is_solo": mixer.isTrackSolo(i) == 1,
        })

    return {"tracks": tracks}


def handle_mixer_set_track_volume(params: dict) -> dict:
    """Set mixer track volume."""
    track = params.get("track", 0)
    volume = params.get("volume", 0.8)
    mixer.setTrackVolume(track, volume)
    return {
        "volume": mixer.getTrackVolume(track),
        "volume_db": mixer.getTrackVolume(track, 1),
    }


def handle_mixer_set_track_pan(params: dict) -> dict:
    """Set mixer track pan."""
    track = params.get("track", 0)
    pan = params.get("pan", 0.0)
    mixer.setTrackPan(track, pan)
    return {"pan": mixer.getTrackPan(track)}


def handle_mixer_mute_track(params: dict) -> dict:
    """Mute/unmute mixer track."""
    track = params.get("track", 0)
    muted = params.get("muted")  # None = toggle

    if muted is None:
        mixer.muteTrack(track, -1)
    else:
        mixer.muteTrack(track, 1 if muted else 0)

    return {
        "is_muted": mixer.isTrackMuted(track) == 1,
        "track_name": mixer.getTrackName(track),
    }


def handle_mixer_solo_track(params: dict) -> dict:
    """Solo/unsolo mixer track."""
    track = params.get("track", 0)
    solo = params.get("solo")  # None = toggle
    mode = params.get("mode", 3)

    if solo is None:
        mixer.soloTrack(track, -1, mode)
    else:
        mixer.soloTrack(track, 1 if solo else 0, mode)

    return {
        "is_solo": mixer.isTrackSolo(track) == 1,
        "track_name": mixer.getTrackName(track),
    }


def handle_mixer_arm_track(params: dict) -> dict:
    """Toggle arm state of mixer track."""
    track = params.get("track", 0)
    mixer.armTrack(track)
    return {
        "is_armed": mixer.isTrackArmed(track) == 1,
        "track_name": mixer.getTrackName(track),
    }


def handle_mixer_set_track_name(params: dict) -> dict:
    """Set mixer track name."""
    track = params.get("track", 0)
    name = params.get("name", "")
    mixer.setTrackName(track, name)
    return {"name": name}


def handle_mixer_set_track_color(params: dict) -> dict:
    """Set mixer track color."""
    track = params.get("track", 0)
    r = params.get("r", 0)
    g = params.get("g", 0)
    b = params.get("b", 0)
    # FL Studio's scripting API takes 0xRRGGBB
    color = (r << 16) | (g << 8) | b
    mixer.setTrackColor(track, color)
    return {"color": f"RGB({r}, {g}, {b})"}


def _hex(color: int) -> str:
    return f"#{color & 0xFFFFFF:06x}"


def _metadata_args(params: dict, max_index: int) -> tuple:
    index, name = params.get("index"), params.get("name")
    values = [params.get(key) for key in ("r", "g", "b")]
    dry_run = params.get("dry_run", True)
    if type(index) is not int or not 1 <= index <= max_index:
        raise ValueError("Metadata index must identify an existing pattern or Playlist track")
    if (
        type(name) is not str
        or not 1 <= len(name) <= 64
        or not name.strip()
        or not name.isprintable()
    ):
        raise ValueError("Name must be 1–64 printable characters")
    if any(type(v) is not int or not 0 <= v <= 255 for v in values):
        raise ValueError("RGB components must be integers between 0 and 255")
    if type(dry_run) is not bool:
        raise ValueError("dry_run must be a boolean")
    r, g, b = values
    return index, name, (r << 16) | (g << 8) | b, dry_run


def _metadata_edit(params: dict, max_index: int, get_name, get_color, set_name, set_color):
    index, name, color, dry_run = _metadata_args(params, max_index)
    before = {"name": get_name(index), "color": _hex(get_color(index))}
    desired = {"name": name, "color": _hex(color)}
    if dry_run:
        return {"status": "preview", "index": index, "before": before, "desired": desired}
    if general.safeToEdit() != 1 or transport.isPlaying() or transport.isRecording():
        raise ValueError("Stop playback and recording and check FL is ready before editing")
    try:
        set_name(index, name)
        set_color(index, color)
        after = {"name": get_name(index), "color": _hex(get_color(index))}
    except Exception as exc:
        raise RuntimeError("Metadata write outcome unknown; inspect FL before retrying") from exc
    if after != desired:
        return {
            "error": "FL metadata readback differs; inspect FL before retrying",
            "index": index,
            "before": before,
            "observed": after,
        }
    return {"status": "applied", "index": index, "before": before, **after}


def handle_patterns_get_all() -> dict:
    """List patterns with name and color without assuming contiguous IDs."""
    return {"patterns": [
        {"index": i, "name": patterns.getPatternName(i), "color": _hex(patterns.getPatternColor(i))}
        for i in range(1, min(10000, patterns.patternMax()) + 1)
        if not patterns.isPatternDefault(i)
    ]}


def handle_patterns_set(params: dict) -> dict:
    """Set a previously populated pattern's name and color."""
    maximum = min(10000, patterns.patternMax())
    index, *_ = _metadata_args(params, maximum)
    if patterns.isPatternDefault(index):
        raise ValueError("Choose a populated pattern; use pattern preparation to create new ones")
    return _metadata_edit(
        params,
        maximum,
        patterns.getPatternName,
        patterns.getPatternColor,
        patterns.setPatternName,
        patterns.setPatternColor,
    )


def handle_playlist_get_tracks() -> dict:
    """List Playlist tracks that have a nonempty custom name."""
    tracks = []
    for i in range(1, min(500, playlist.trackCount()) + 1):
        name = playlist.getTrackName(i)
        if name and name != f"Track {i}":
            tracks.append({"index": i, "name": name, "color": _hex(playlist.getTrackColor(i))})
    return {"tracks": tracks}


def handle_playlist_set_track(params: dict) -> dict:
    """Set one existing Playlist track's display name and color."""
    return _metadata_edit(
        params,
        min(500, playlist.trackCount()),
        playlist.getTrackName,
        playlist.getTrackColor,
        playlist.setTrackName,
        playlist.setTrackColor,
    )


def handle_mixer_set_stereo_sep(params: dict) -> dict:
    """Set mixer track stereo separation."""
    track = params.get("track", 0)
    separation = params.get("separation", 0.0)
    mixer.setTrackStereoSep(track, separation)
    return {"separation": separation}


# =============================================================================
# Channel Handlers
# =============================================================================


def handle_channels_get_count(params: dict) -> dict:
    """Get number of channels."""
    global_count = params.get("global_count", True)
    return {"count": channels.channelCount(global_count)}


def handle_channels_get_info(params: dict) -> dict:
    """Get info about a channel."""
    index = params.get("index", 0)
    use_global = params.get("use_global", True)

    return {
        "index": index,
        "name": channels.getChannelName(index, use_global),
        "color": hex(channels.getChannelColor(index, use_global)),
        "volume": channels.getChannelVolume(index, 0, use_global),
        "pan": channels.getChannelPan(index, use_global),
        "pitch": channels.getChannelPitch(index, useGlobalIndex=use_global),
        "is_muted": channels.isChannelMuted(index, use_global) == 1,
        "is_solo": channels.isChannelSolo(index, use_global) == 1,
        "is_selected": channels.isChannelSelected(index, use_global) == 1,
        "target_fx_track": channels.getTargetFxTrack(index, use_global),
    }


def handle_channels_get_all() -> dict:
    """Get info about all channels."""
    channels_list = []
    count = channels.channelCount(True)

    for i in range(count):
        channels_list.append({
            "index": i,
            "name": channels.getChannelName(i, True),
            "is_muted": channels.isChannelMuted(i, True) == 1,
            "is_selected": channels.isChannelSelected(i, True) == 1,
            "target_fx_track": channels.getTargetFxTrack(i, True),
        })

    return {"channels": channels_list}


def handle_channels_get_selected() -> dict:
    """Get currently selected channel."""
    index = channels.selectedChannel(canBeNone=True, indexGlobal=True)

    if index is None or index < 0:
        return {"channel": None}

    return {
        "channel": {
            "index": index,
            "name": channels.getChannelName(index, True),
            "volume": channels.getChannelVolume(index, 0, True),
            "pan": channels.getChannelPan(index, True),
            "is_muted": channels.isChannelMuted(index, True) == 1,
            "is_solo": channels.isChannelSolo(index, True) == 1,
        }
    }


def handle_channels_select(params: dict) -> dict:
    """Select/deselect a channel."""
    index = params.get("index", 0)
    select = params.get("select", True)
    channels.selectChannel(index, 1 if select else 0, True)
    return {
        "selected": select,
        "channel_name": channels.getChannelName(index, True),
    }


def handle_channels_select_one(params: dict) -> dict:
    """Select only one channel, deselecting others."""
    index = params.get("index", 0)
    channels.selectOneChannel(index, True)
    return {"channel_name": channels.getChannelName(index, True)}


def handle_channels_trigger_note(params: dict) -> dict:
    """Trigger a MIDI note on a channel."""
    channel = params.get("channel", 0)
    note = params.get("note", 60)
    velocity = params.get("velocity", 100)
    midi_channel = params.get("midi_channel", -1)
    channels.midiNoteOn(channel, note, velocity, midi_channel)
    return {"triggered": True, "note": note, "velocity": velocity}


def handle_channels_set_volume(params: dict) -> dict:
    """Set channel volume."""
    index = params.get("index", 0)
    volume = params.get("volume", 0.8)
    channels.setChannelVolume(index, volume, 0, True)
    return {
        "volume": channels.getChannelVolume(index, 0, True),
        "channel_name": channels.getChannelName(index, True),
    }


def handle_channels_set_pan(params: dict) -> dict:
    """Set channel pan."""
    index = params.get("index", 0)
    pan = params.get("pan", 0.0)
    channels.setChannelPan(index, pan, 0, True)
    return {
        "pan": channels.getChannelPan(index, True),
        "channel_name": channels.getChannelName(index, True),
    }


def handle_channels_mute(params: dict) -> dict:
    """Mute/unmute channel."""
    index = params.get("index", 0)
    muted = params.get("muted")  # None = toggle

    if muted is None:
        channels.muteChannel(index, -1, True)
    else:
        channels.muteChannel(index, 1 if muted else 0, True)

    return {
        "is_muted": channels.isChannelMuted(index, True) == 1,
        "channel_name": channels.getChannelName(index, True),
    }


def handle_channels_solo(params: dict) -> dict:
    """Solo/unsolo channel."""
    index = params.get("index", 0)
    solo = params.get("solo")  # None = toggle

    if solo is None:
        channels.soloChannel(index, -1, True)
    else:
        channels.soloChannel(index, 1 if solo else 0, True)

    return {
        "is_solo": channels.isChannelSolo(index, True) == 1,
        "channel_name": channels.getChannelName(index, True),
    }


def handle_channels_set_name(params: dict) -> dict:
    """Set channel name."""
    index = params.get("index", 0)
    name = params.get("name", "")
    channels.setChannelName(index, name, True)
    return {"name": name}


def handle_channels_set_color(params: dict) -> dict:
    """Set channel color."""
    index = params.get("index", 0)
    r = params.get("r", 0)
    g = params.get("g", 0)
    b = params.get("b", 0)
    # FL Studio's scripting API takes 0xRRGGBB
    color = (r << 16) | (g << 8) | b
    channels.setChannelColor(index, color, True)
    return {"color": f"RGB({r}, {g}, {b})"}


def handle_channels_route_to_mixer(params: dict) -> dict:
    """Route channel to mixer track."""
    channel_index = params.get("channel_index", 0)
    mixer_track = params.get("mixer_track", 0)
    channels.setTargetFxTrack(channel_index, mixer_track, True)
    return {
        "channel_name": channels.getChannelName(channel_index, True),
        "mixer_track": mixer_track,
    }


# =============================================================================
# Step Sequencer Handlers
# =============================================================================


def guarded_grid_edit(params: dict) -> dict:
    """Guard a bounded, first-bar drum edit from stale selection and lost replies."""
    pattern = params["pattern"]
    channel = params["channel"]
    positions = params["positions"]
    values = params["values"]
    expected = params.get("expected_before")
    dry_run = params.get("dry_run", True)
    if (
        type(pattern) is not int or pattern < 1
        or type(channel) is not int or not 0 <= channel < channels.channelCount(True)
        or not isinstance(positions, list) or not 1 <= len(positions) <= 16
        or any(type(x) is not int or not 0 <= x < 16 for x in positions)
        or len(set(positions)) != len(positions)
        or not isinstance(values, list) or len(values) != len(positions)
        or any(type(x) is not bool for x in values)
        or type(dry_run) is not bool
    ):
        raise ValueError("Invalid first-bar grid edit")
    target = (pattern, params["pattern_name"], channel, params["channel_name"])
    if any(not isinstance(x, str) or not x for x in (target[1], target[3])):
        raise ValueError("Supply exact nonempty pattern and channel names")

    def validate_target():
        if not general.safeToEdit() or transport.isPlaying() or transport.isRecording():
            raise ValueError("Stop FL playback and recording before applying a grid edit")
        if (
            patterns.patternNumber() != pattern
            or patterns.getPatternName(pattern) != target[1]
            or channels.getChannelName(channel, True) != target[3]
        ):
            raise ValueError("Target changed; inspect the open project before applying")

    def read_steps():
        raw = [channels.getGridBit(channel, p, True) for p in positions]
        if any(v not in (0, 1) for v in raw):
            raise RuntimeError("FL returned an unreadable grid position")
        return [bool(v) for v in raw]

    validate_target()
    before = read_steps()
    receipt = {"pattern": pattern, "pattern_name": target[1], "channel": channel,
               "channel_name": target[3], "positions": positions, "before": before, "planned": values,
               "project_session": PROJECT_SESSION, "project_title": general.getProjectTitle()}
    if dry_run:
        return {**receipt, "status": "preview", "after": before}
    if (
        params.get("project_session") != PROJECT_SESSION
        or not isinstance(expected, list) or any(type(x) is not bool for x in expected)
        or expected != before
    ):
        raise ValueError("Grid changed or preview missing; no steps were written")
    if before == values:
        return {**receipt, "status": "verified_no_change", "after": before}
    try:
        for p, old, new in zip(positions, before, values):
            if old != new:
                channels.setGridBit(channel, p, int(new), True)
        validate_target()
        after = read_steps()
        if after != values:
            raise RuntimeError("Grid readback differs from plan")
    except Exception:
        try:
            validate_target()
            for p, old in zip(positions, before):
                channels.setGridBit(channel, p, int(old), True)
            restored = read_steps() == before
        except Exception:
            restored = False
        return {**receipt, "error": "Edit failed; inspect FL before another write",
                "status": "rollback_verified" if restored else "outcome_unknown"}
    return {**receipt, "status": "verified", "after": after}


def handle_channels_get_grid_bit(params: dict) -> dict:
    """Get whether a step is active."""
    channel = params.get("channel", 0)
    position = params.get("position", 0)
    return {"value": channels.getGridBit(channel, position, True) == 1}


def handle_channels_set_grid_bit(params: dict) -> dict:
    """Set a step on or off."""
    channel = params.get("channel", 0)
    position = params.get("position", 0)
    value = params.get("value", False)
    channels.setGridBit(channel, position, 1 if value else 0, True)
    return {
        "value": value,
        "channel_name": channels.getChannelName(channel, True),
    }


def handle_channels_get_step_sequence(params: dict) -> dict:
    """Get step sequence for a channel."""
    channel = params.get("channel", 0)
    steps = params.get("steps", 16)
    sequence = []

    for i in range(steps):
        sequence.append(channels.getGridBit(channel, i, True) == 1)

    return {"sequence": sequence}


def handle_channels_set_step_sequence(params: dict) -> dict:
    """Set complete step sequence for a channel."""
    channel = params.get("channel", 0)
    pattern = params.get("pattern", [])

    for i, value in enumerate(pattern):
        channels.setGridBit(channel, i, 1 if value else 0, True)

    active_steps = sum(pattern)
    return {
        "active_steps": active_steps,
        "total_steps": len(pattern),
        "channel_name": channels.getChannelName(channel, True),
    }


# =============================================================================
# Plugin Handlers
# =============================================================================


def guarded_parallel_send(params: dict, *, sidechain=False) -> dict:
    """Set one reviewed mixer edge, keeping existing direct Master paths unchanged."""
    global SEND_PREVIEW
    src, dst = params["source"], params["destination"]
    source_name, destination_name = params["source_name"], params["destination_name"]
    enabled, level = params["enabled"], params.get("level")
    token = params.get("preview_token")
    if (
        type(src) is not int or type(dst) is not int or src == dst
        or not (1 <= src < mixer.trackCount() and 1 <= dst < mixer.trackCount())
        or not all(isinstance(x, str) and x.strip() for x in (source_name, destination_name))
        or type(enabled) is not bool
        or (enabled and (
            type(level) not in (float, int) or not (
                level == 0 if sidechain else 0 < level <= 1
            )
        ))
        or (not enabled and level is not None)
    ):
        raise ValueError("Use two different named inserts and a nonzero send level up to 1")
    getter = getattr(mixer, "getRouteToLevel", None)
    setter = getattr(mixer, "setRouteToLevel", None)
    if not callable(getter) or not callable(setter):
        raise ValueError("This FL host does not expose mixer send levels (API 36+)")

    def inspect():
        if not general.safeToEdit() or transport.isPlaying() or transport.isRecording():
            raise ValueError("Stop FL playback and recording before a send edit")
        if (mixer.getTrackName(src), mixer.getTrackName(dst)) != (source_name, destination_name):
            raise ValueError("Mixer insert names no longer match")
        main_flags = tuple(bool(mixer.getRouteSendActive(i, 0)) for i in (src, dst))
        if not sidechain and not all(main_flags):
            raise ValueError("Both inserts must already have independent direct Master routes")
        # Track volumes use a different fader scale; read the levels of the actual route edges.
        dry = tuple(getter(i, 0) if flag else None
                    for i, flag in zip((src, dst), main_flags))
        active = bool(mixer.getRouteSendActive(src, dst))
        amount = getter(src, dst) if active else None
        levels = [value for value, open_route in zip(dry, main_flags) if open_route]
        if active:
            levels.append(amount)
        if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in levels):
            raise ValueError("FL sent an unreadable route level")
        return dry, (active, amount)

    def feedback():
        stack, seen = [dst], set()
        while stack:
            track = stack.pop()
            if track == src:
                raise ValueError("Parallel send would create a feedback loop")
            if track not in seen:
                seen.add(track)
                stack.extend(
                    i for i in range(mixer.trackCount())
                    if i != track and mixer.getRouteSendActive(track, i)
                )

    def apply(state):
        on, target_level = state
        current = bool(mixer.getRouteSendActive(src, dst))
        if on:
            feedback()
        if on and sidechain and not current:
            # Set and confirm zero before activation; do not momentarily create an audible send.
            previous = getter(src, dst)
            if type(previous) not in (int, float) or not 0 <= previous <= 1:
                raise RuntimeError("FL did not expose the inactive edge level")
            setter(src, dst, 0.0)
            if getter(src, dst) != 0:
                setter(src, dst, previous)
                raise RuntimeError("Could not arm the inactive edge at zero")
        if current != on:
            mixer.setRouteTo(src, dst, int(on), True)
        if on and not sidechain:
            setter(src, dst, target_level)

    def matches(observed, wanted):
        a, b = observed[1], wanted[1]
        return observed[0] == wanted[0] and (
            a is b if a is None or b is None else (a == b if sidechain else abs(a - b) <= 1e-4)
        )

    dry, before = inspect()
    if sidechain and before[0] and before[1] != 0:
        raise ValueError("Refusing to replace or remove an existing audible send")
    if enabled:
        feedback()
    requested = enabled, level
    plan = PROJECT_SESSION, src, dst, source_name, destination_name, dry, before, requested, sidechain
    receipt = {
        "source": src, "destination": dst, "source_name": source_name,
        "destination_name": destination_name, "before": before, "proposed": requested,
        "direct_master_levels": dry, "route_kind": "sidechain" if sidechain else "parallel",
    }
    if token is None:
        stamp = time.monotonic_ns()
        token = f"send.{PROJECT_SESSION}.{stamp}"
        SEND_PREVIEW = token, stamp, plan
        return {**receipt, "status": "preview", "preview_token": token, "expires_in_seconds": 120}
    saved = SEND_PREVIEW
    if not saved or token != saved[0]:
        raise ValueError("Send preview missing or already used")
    SEND_PREVIEW = None
    if saved[2] != plan or time.monotonic_ns() - saved[1] > 120_000_000_000:
        raise ValueError("Send preview expired or routing changed; no write attempted")
    if matches(before, requested):
        return {**receipt, "status": "verified_no_change", "observed": before}
    try:
        apply(requested)
        now_dry, after = inspect()
        if now_dry != dry or not matches(after, requested):
            raise RuntimeError("Send readback differs from requested route")
    except Exception:
        try:
            if inspect()[0] != dry:
                raise RuntimeError("Unexpected change to dry routing")
            apply(before)
            now_dry, after = inspect()
            rolled_back = now_dry == dry and matches(after, before)
        except Exception:
            after, rolled_back = None, False
        return {
            **receipt, "error": "Send write did not match readback",
            "status": "rollback_verified" if rolled_back else "outcome_unknown",
            "observed": after,
        }
    return {**receipt, "status": "verified", "observed": after}


def _effect_slot_layout(track):
    if type(track) is not int or not 1 <= track < mixer.trackCount() - 1:
        raise ValueError("Provide an existing non-Master mixer insert")
    counter = getattr(mixer, "getSlotCount", None)
    count = counter(track) if counter is not None else 10
    if type(count) is not int or not 0 <= count <= 25:
        raise ValueError("FL returned an unsupported effect-slot count")
    return count


def _effect_slot_identity(track, slot):
    if not plugins.isValid(track, slot):
        return None
    return (plugins.getPluginName(track, slot), plugins.getPluginName(track, slot, True),
            plugins.getParamCount(track, slot))


def _read_effect_mix(track, slot):
    level = mixer.getPluginMixLevel(track, slot)
    if type(level) not in (int, float) or not 0 <= level <= 1:
        raise ValueError("FL returned an unreadable effect mix value")
    return level


def inspect_effect_slots(params):
    track = params["track"]
    count = _effect_slot_layout(track)
    read_enabled = getattr(mixer, "getPluginMuteState", None)
    rows = []
    for slot in range(count):
        identity = _effect_slot_identity(track, slot)
        if identity is None:
            continue
        rows.append({
            "slot_index": slot, "plugin": identity[0], "instance_name": identity[1],
            "mix": _read_effect_mix(track, slot) if hasattr(mixer, "getPluginMixLevel") else None,
            "enabled": bool(read_enabled(track, slot)) if read_enabled is not None else None,
        })
    return {"track": track, "track_name": mixer.getTrackName(track), "slot_count": count,
            "slot_count_reported_by_host": hasattr(mixer, "getSlotCount"), "loaded": rows}


def guarded_effect_mix(params):
    """Preview a wet/dry edit on one existing named slot and verify live readback."""
    global EFFECT_MIX_PREVIEW, EFFECT_MIX_PENDING
    if EFFECT_MIX_PENDING is not None:
        if time.monotonic_ns() - EFFECT_MIX_PENDING[1] > 2_000_000_000:
            EFFECT_MIX_PENDING = None
            return {"status": "outcome_unknown",
                    "error": "Earlier write was not verified; inspect before retrying"}
        raise ValueError("A mixer mix write awaits verification; do not retry")
    track, slot = params["track"], params["slot_index"]
    name, plugin_name = params["track_name"], params["plugin_name"]
    desired, token = params["mix"], params.get("preview_token")
    if type(slot) is not int or slot < 0 or type(desired) not in (float, int):
        raise ValueError("Provide a zero-based slot and normalized mix")
    if not 0 <= desired <= 1 or not all(isinstance(n, str) and n.strip() for n in
                                        (name, plugin_name)):
        raise ValueError("Provide exact names and a mix from 0 to 1")
    if not hasattr(mixer, "getPluginMixLevel") or not hasattr(mixer, "setPluginMixLevel"):
        raise ValueError("This FL build does not expose effect-slot mix control")

    def inspect():
        if not general.safeToEdit() or transport.isPlaying() or transport.isRecording():
            raise ValueError("Stop playback and recording before editing an effect mix")
        layout = _effect_slot_layout(track)
        if slot >= layout or mixer.getTrackName(track) != name:
            raise ValueError("Mixer insert or slot differs; no edit attempted")
        identity = _effect_slot_identity(track, slot)
        if identity is None or identity[0] != plugin_name:
            raise ValueError("Plugin identity differs; no edit attempted")
        return (PROJECT_SESSION, general.getProjectTitle(), layout, identity), _read_effect_mix(
            track, slot,
        )

    target, before = inspect()
    plan = (track, slot, name, desired, target, before)
    receipt = {"track": track, "slot_index": slot, "track_name": name, "plugin": plugin_name,
               "instance_name": target[3][1], "project": target[1],
               "before": before, "proposed": desired}
    if token is None:
        stamp = time.monotonic_ns()
        token = f"{PROJECT_SESSION}.mix.{stamp}"
        EFFECT_MIX_PREVIEW = (token, stamp, plan)
        return {**receipt, "status": "preview", "preview_token": token, "expires_in_seconds": 120}
    record = EFFECT_MIX_PREVIEW
    if not record or token != record[0]:
        raise ValueError("Effect mix preview missing or already used")
    EFFECT_MIX_PREVIEW = None
    if time.monotonic_ns() - record[1] > 120_000_000_000 or plan != record[2]:
        raise ValueError("Effect mix preview expired or changed; no edit attempted")

    if abs(before - desired) <= 1e-4:
        return {**receipt, "status": "verified_no_change", "observed": before}
    try:
        mixer.setPluginMixLevel(track, slot, desired, midi.PIM_None)
    except Exception:
        return {**receipt, "error": "FL did not confirm the write; inspect before retrying",
                "status": "outcome_unknown"}
    # FL smooths this event after the MIDI callback returns. An immediate getter
    # can return the old value even though the requested change is queued.
    EFFECT_MIX_PENDING = (token, time.monotonic_ns(), inspect, target, receipt)
    return {**receipt, "status": "pending_readback", "transaction_token": token}


def effect_mix_status(params):
    global EFFECT_MIX_PENDING
    record = EFFECT_MIX_PENDING
    if not record or params.get("transaction_token") != record[0]:
        return {"status": "outcome_unknown", "error": "Effect mix transaction missing or stale"}
    token, stamp, inspect, target, receipt = record
    elapsed = time.monotonic_ns() - stamp

    def unknown():
        return {**receipt, "status": "outcome_unknown",
                "error": "Effect mix outcome could not be verified; inspect before retrying"}

    try:
        identity, observed = inspect()
        if identity != target:
            raise RuntimeError("Effect slot no longer matches the preview")
    except Exception:
        EFFECT_MIX_PENDING = None
        return unknown()
    if elapsed >= 35_000_000 and abs(observed - receipt["proposed"]) <= 1e-4:
        EFFECT_MIX_PENDING = None
        return {**receipt, "status": "verified", "observed": observed}
    if elapsed < 650_000_000:
        return {**receipt, "status": "pending_readback", "transaction_token": token}
    EFFECT_MIX_PENDING = None
    # If the settled control is neither the old nor requested value, a person
    # may have touched it. Do not clobber that value by writing a rollback.
    if abs(observed - receipt["before"]) > 1e-4:
        return {**unknown(), "observed": observed}
    # The full settling window elapsed with the previous value still present.
    # Leave it untouched and report that no change was verified.
    return {**receipt, "status": "unchanged_readback", "observed": observed,
            "error": "Effect mix did not settle to the requested value"}


def guarded_plugin_edit(params: dict) -> dict:
    """Preview one loaded instance, then apply reviewed values with rollback."""
    global PLUGIN_PREVIEW
    index, slot = params["index"], params.get("slot_index", -1)
    expected = params["plugin_name"]
    requested = params["edits"]
    token = params.get("preview_token")
    if type(index) is not int or type(slot) is not int or slot < -1 or slot > 9:
        raise ValueError("Invalid native plugin location")
    target_count = mixer.trackCount() if slot >= 0 else channels.channelCount(True)
    if not 0 <= index < target_count or not isinstance(expected, str) or not expected.strip():
        raise ValueError("Provide a valid location and the exact native plugin name")
    if not isinstance(requested, list) or not 1 <= len(requested) <= 8:
        raise ValueError("Review one to eight parameters at a time")
    edits, seen = [], set()
    for row in requested:
        if not isinstance(row, dict):
            raise ValueError("Invalid parameter edit")
        pos, name, value = row.get("param_index"), row.get("param_name"), row.get("value")
        if (
            type(pos) is not int or pos < 0 or pos in seen
            or not isinstance(name, str) or not name.strip()
            or type(value) not in (int, float) or not 0 <= value <= 1
        ):
            raise ValueError("Use unique parameter indices, exact names and values from 0 to 1")
        seen.add(pos)
        edits.append((pos, name, value))

    def inspect():
        if not general.safeToEdit() or transport.isPlaying() or transport.isRecording():
            raise ValueError("Stop playback and recording before inspecting a patch edit")
        if (
            not plugins.isValid(index, slot, True)
            or plugins.getPluginName(index, slot, False, True) != expected
        ):
            raise ValueError("Plugin identity differs; no edit attempted")
        count = plugins.getParamCount(index, slot, True)
        target = (PROJECT_SESSION, general.getProjectTitle(),
                  plugins.getPluginName(index, slot, True, True), count)
        values = []
        for pos, name, _ in edits:
            if pos >= count or plugins.getParamName(pos, index, slot, True) != name:
                raise ValueError("Parameter mapping differs; no edit attempted")
            current = plugins.getParamValue(pos, index, slot, True)
            if type(current) not in (int, float) or not 0 <= current <= 1:
                raise ValueError("FL returned an unreadable normalized value")
            values.append(current)
        return target, values

    target, before = inspect()
    plan = (index, slot, expected, tuple(edits), target)
    receipt = {"plugin": expected, "instance_name": target[2], "index": index, "slot_index": slot,
               "project": target[1], "edits": [
                   {"param_index": pos, "param_name": name, "before": val, "proposed": desired}
                   for (pos, name, desired), val in zip(edits, before)
               ]}
    if token is None:
        stamp = time.monotonic_ns()
        token = f"{PROJECT_SESSION}.{stamp}"
        PLUGIN_PREVIEW = (token, stamp, plan, before)
        return {**receipt, "status": "preview", "preview_token": token, "expires_in_seconds": 120}
    record = PLUGIN_PREVIEW
    if not record or token != record[0]:
        raise ValueError("Preview missing or already used")
    PLUGIN_PREVIEW = None  # Consume even if the starting state has changed.
    if time.monotonic_ns() - record[1] > 120_000_000_000 or plan != record[2] or before != record[3]:
        raise ValueError("Preview expired or starting state changed; no parameters written")
    desired = [row[2] for row in edits]
    changed = [i for i, (old, new) in enumerate(zip(before, desired)) if abs(old - new) > 1e-5]
    if not changed:
        return {**receipt, "status": "verified_no_change", "observed": before}
    attempted = []
    try:
        for i in changed:
            attempted.append(i)
            plugins.setParamValue(desired[i], edits[i][0], index, slot, midi.PIM_None, True)
        now_target, observed = inspect()
        if now_target != target or any(abs(v - x) > 1e-5 for v, x in zip(observed, desired)):
            raise RuntimeError("Plugin readback differs from reviewed values")
    except Exception:
        try:
            current, _ = inspect()
            if current != target:
                raise RuntimeError("Plugin target changed; do not write rollback")
            for i in reversed(attempted):
                plugins.setParamValue(before[i], edits[i][0], index, slot, midi.PIM_None, True)
            current, observed = inspect()
            restored = current == target and all(
                abs(v - x) <= 1e-5 for v, x in zip(observed, before)
            )
        except Exception:
            observed, restored = None, False
        return {**receipt, "error": "Patch write did not match verified readback",
                "status": "rollback_verified" if restored else "outcome_unknown",
                "observed": observed}
    return {**receipt, "status": "verified", "observed": observed}


def handle_plugins_is_valid(params: dict) -> dict:
    """Check if plugin exists at location."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        valid = plugins.isValid(index, slot_index, True)
    else:
        valid = plugins.isValid(index, -1, use_global)

    return {"valid": valid == 1}


def handle_plugins_get_name(params: dict) -> dict:
    """Get plugin name."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    # getPluginName's 3rd argument is userName, NOT useGlobalIndex:
    # getPluginName(index, slotIndex, userName, useGlobalIndex).
    # userName=True returns the name the user gave the channel/slot instead.
    if slot_index >= 0:
        name = plugins.getPluginName(index, slot_index, False, True)
    else:
        name = plugins.getPluginName(index, -1, False, use_global)

    return {"name": name}


def handle_plugins_get_param_count(params: dict) -> dict:
    """Get number of plugin parameters."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        count = plugins.getParamCount(index, slot_index, True)
    else:
        count = plugins.getParamCount(index, -1, use_global)

    return {"count": count}


def handle_plugins_get_params(params: dict) -> dict:
    """Get all plugin parameters."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)
    max_params = params.get("max_params", 50)

    if slot_index >= 0:
        param_count = plugins.getParamCount(index, slot_index, True)
    else:
        param_count = plugins.getParamCount(index, -1, use_global)

    param_list = []
    for i in range(min(param_count, max_params)):
        try:
            if slot_index >= 0:
                name = plugins.getParamName(i, index, slot_index, True)
                value = plugins.getParamValue(i, index, slot_index, True)
                value_str = plugins.getParamValueString(i, index, slot_index, True)
            else:
                name = plugins.getParamName(i, index, -1, use_global)
                value = plugins.getParamValue(i, index, -1, use_global)
                value_str = plugins.getParamValueString(i, index, -1, use_global)

            param_list.append({
                "index": i,
                "name": name,
                "value": value,
                "value_string": value_str,
            })
        except Exception as e:
            print(f"Warning: could not read param {i}: {e}")
            continue

    return {"params": param_list}


def handle_plugins_get_param_value(params: dict) -> dict:
    """Get specific parameter value."""
    param_index = params.get("param_index", 0)
    plugin_index = params.get("plugin_index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        name = plugins.getParamName(param_index, plugin_index, slot_index, True)
        value = plugins.getParamValue(param_index, plugin_index, slot_index, True)
        value_str = plugins.getParamValueString(param_index, plugin_index, slot_index, True)
    else:
        name = plugins.getParamName(param_index, plugin_index, -1, use_global)
        value = plugins.getParamValue(param_index, plugin_index, -1, use_global)
        value_str = plugins.getParamValueString(param_index, plugin_index, -1, use_global)

    return {
        "index": param_index,
        "name": name,
        "value": value,
        "value_string": value_str,
    }


def handle_plugins_set_param_value(params: dict) -> dict:
    """Set plugin parameter value."""
    param_index = params.get("param_index", 0)
    value = params.get("value", 0.0)
    plugin_index = params.get("plugin_index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    # setParamValue's 5th argument is pickupMode, NOT useGlobalIndex:
    # setParamValue(value, paramIndex, index, slotIndex, pickupMode, useGlobalIndex).
    # Passing True there enables pickup mode and the value is silently ignored.
    pim_none = midi.PIM_None
    if slot_index >= 0:
        name = plugins.getParamName(param_index, plugin_index, slot_index, True)
        plugins.setParamValue(value, param_index, plugin_index, slot_index, pim_none, True)
        new_value = plugins.getParamValue(param_index, plugin_index, slot_index, True)
        value_str = plugins.getParamValueString(param_index, plugin_index, slot_index, True)
    else:
        name = plugins.getParamName(param_index, plugin_index, -1, use_global)
        plugins.setParamValue(value, param_index, plugin_index, -1, pim_none, use_global)
        new_value = plugins.getParamValue(param_index, plugin_index, -1, use_global)
        value_str = plugins.getParamValueString(param_index, plugin_index, -1, use_global)

    return {
        "name": name,
        "value": new_value,
        "value_string": value_str,
    }


def handle_plugins_get_preset_count(params: dict) -> dict:
    """Get number of plugin presets."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        count = plugins.getPresetCount(index, slot_index, True)
    else:
        count = plugins.getPresetCount(index, -1, use_global)

    return {"count": count}


def handle_plugins_next_preset(params: dict) -> dict:
    """Switch to next preset."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        plugin_name = plugins.getPluginName(index, slot_index, False, True)
        plugins.nextPreset(index, slot_index, True)
    else:
        plugin_name = plugins.getPluginName(index, -1, False, use_global)
        plugins.nextPreset(index, -1, use_global)

    return {"plugin_name": plugin_name}


def handle_plugins_prev_preset(params: dict) -> dict:
    """Switch to previous preset."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    if slot_index >= 0:
        plugin_name = plugins.getPluginName(index, slot_index, False, True)
        plugins.prevPreset(index, slot_index, True)
    else:
        plugin_name = plugins.getPluginName(index, -1, False, use_global)
        plugins.prevPreset(index, -1, use_global)

    return {"plugin_name": plugin_name}


def handle_plugins_get_color(params: dict) -> dict:
    """Get plugin color."""
    index = params.get("index", 0)
    slot_index = params.get("slot_index", -1)
    use_global = params.get("use_global", True)

    # getColor's 3rd argument is the colour flag and its 4th is paramIndex
    # (the stubs leave paramIndex out), NOT useGlobalIndex:
    # getColor(index, slotIndex, flag, paramIndex, useGlobalIndex).
    # useGlobalIndex is passed by name so it cannot land in paramIndex.
    if slot_index >= 0:
        color = plugins.getColor(index, slot_index, midi.GC_BackgroundColor, useGlobalIndex=True)
    else:
        color = plugins.getColor(index, -1, midi.GC_BackgroundColor, useGlobalIndex=use_global)

    return {"color": hex(color)}
