# FL Studio native API qualification

The [IL-Group Python stubs](https://github.com/IL-Group/FL-Studio-API-Stubs)
are useful autocomplete and source-reading aids. They are marked unmaintained.
Use the [Image-Line MIDI scripting reference](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/midi_scripting.htm)
and a real installed FL build to qualify behavior. Do not ship their source as
the MCP runtime or infer new host features from a type signature.

## What the bridge can reasonably target

| Capability | API evidence and next qualification |
| --- | --- |
| Parallel FX sends | Active edges use `mixer.setRouteTo` and `getRouteSendActive`. Send level has separate `setRouteToLevel` / `getRouteToLevel` calls (API 36). Preview the exact edge and amount, leave direct-to-master unchanged, reject feedback, then render a wet-only bus and read back after save/reopen. |
| Effect mix and bypass | Slot wet/dry has separate `getPluginMixLevel` / `setPluginMixLevel` (API 37). Check slot-specific API support before enabling bypass tools or mapping plugin-defined numeric parameters to dB, Hz or percentages. |
| Plugin loading | `ui.showPicker` opens FL's picker; that does not load a named plugin. A user-prepared template or a verified UI operation is not an API-level loader. |
| Recorded automation | `mixer.automateEvent` and recording flags operate on event IDs. They are not Playlist Automation Clip creation calls. A dedicated test must prove the exact parameter's recording while not overwriting notes or existing events. |
| Hardware assignment | `device.linkToLastTweaked` is a hardware link, not assignment of a newly drawn internal automation clip. Verify an explicit event ID, the documented return status, and linked parameter readback on a disposable project. |
| Editable Playlist automation | Use Image-Line's [native Automation Clip workflow](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/playlist_automationclip.htm) as the acceptance test. An editable clip needs the correct start, length, points, interpolation and link, then save/reopen and an audible render. No documented direct constructor was found in the public MIDI script API. |

## Known stub differences

In the [pinned stub snapshot](https://github.com/IL-Group/FL-Studio-API-Stubs/blob/9b4c7fa8fd2ac62af3478cdb2faa29f3f7c04e4c/src/midi_controller_scripting/plugins/__init__.py),
`getColor` omits the official `paramIndex` argument before the global index.
`getParamValueString` declares a pickup-mode argument absent from Image-Line's
documented getter; `setParamValue` really does have pickup mode. Read the
official signatures, and qualify meaningful details like global indexing in
grouped Channel Rack sessions on the actual target version. Opening a MIDI
port, or knowing a version number, is not equivalent to that live proof.

### Parallel send control

`fl_edit_parallel_send` previews one edge and level between two already-named
mixer inserts. It refuses feedback paths, zero-level sidechain-style sends,
missing direct-to-Master paths, stale state, and unverified readback. It does
not load an effect, stretch an impulse response, or create compressor
sidechain input assignments. Always verify on a scratch project first.

Verified on macOS in FL Studio 26.1.7.5421: Insert 4 → Insert 6 at normalized
0.35 survived save/reopen. Both direct Master levels stayed 0.8. An overlapping
reverse edge and the earlier preview token were refused. Changing the level,
disabling the send, and restoring it all read back as requested. Native split
WAVs contained signal on both inserts; the return was 14.63 dB below the
source in this fixture, with 0.99999 sample correlation because no effect was
loaded. This verifies a live parallel signal path, not Convolver setup or
sidechain compression.


### Effect slot mix

`fl_list_effect_slots` inspects one non-Master insert and reports loaded
plugins and wet/dry levels. It uses the host's dynamic slot count when
available, otherwise the legacy ten-slot layout. An on/off flag is only shown
when the host exposes it. `fl_edit_effect_mix` binds a stopped-project preview
to the exact named track, slot, plugin identity and starting value. It writes
one normalized mixer-slot mix, not the plugin's internal wet/dry parameter.
It does not change routing, bypass, automation or the plugin itself.

On macOS FL Studio 26.1.7 with MIDI scripting API 45, the immediate getter
still returned the previous value after an acknowledged write. The MCP now
waits for a separate settled readback. In a scratch FLP, a real stdio MCP call
changed Fruity Compressor from 0.375 to 0.625; the adjacent Fruity Limiter
remained at 1.0. Saving and reopening preserved both; the earlier preview was
rejected. If readback differs or the project changes, inspect before trying
again. The tool does not overwrite an unexpected third value during recovery.
Dynamic layouts above ten slots have unit coverage only, not native proof.


### Preloaded convolution return

Load [Fruity Convolver](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/plugins/Fruity%20Convolver.htm)
in an empty scratch insert via FL's picker. Keep the source's direct Master path
intact. Preview the exact exposed Dry level and Wet level separately from the
mixer slot blend. Set Convolver's dry control to 0 and audition at conservative
wet gain. Create a guarded parallel send, save, and render the source, return
and Master separately with Master effects disabled. `fl_verify_parallel_return`
compares those aligned 44.1 kHz PCM16 files with a separate dry-only bounce.
It rejects changed dry samples, clipping, an absent wet tail, and a Master that
does not match the two audible stems. This check is meant for controlled
scratch sessions, not mixes with other buses or Master processing.

On macOS FL Studio 26.1.7, a preloaded Fruity Convolver with its default
impulse was configured by the guarded MCP methods: Dry level 0, Wet level
0.72 (the plugin read −16.9 dB), mixer-slot blend 1, and parallel send 0.28.
The first 88,200 of the dry split matched the dry-only bounce sample for
sample. After frame 90,000 the dry split was zero and the wet tail peaked at
−18.90 dBFS. The Master peaked at −7.81 dBFS and differed from the dry plus
wet sum by at most one PCM16 step. Reopen preserved the Dry/Wet values, send
level, and both 0.8 direct Master levels. An initial 100% Wet-level test
clipped despite the send being below unity, so normalized knob values are not
a substitute for metering.

This does not qualify loading custom impulses or two-audio-input ring
modulation. On the same fixture the stock Frequency Shifter used its
internal 200 Hz oscillator and produced 500 and 900 Hz from a 700 Hz input;
the desired external 1100 Hz input would instead give 400 and 1800 Hz.

### Live changed-flag preflight

`fl_get_live_project_save_status` reads
[Image-Line's documented changed flag](https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/midi_scripting.htm#general).
Flag 0 means the host reports clean; 1 means dirty; 2 is still dirty even
though the autosave flag is clean. A project loading, a failed load, an older
controller without this action, or an unknown flag is not a clean result.

Use this as read-only evidence alongside a positively identified scratch file
and a verified checkpoint. The project title is only metadata. A clean result
does not prove anything was ever saved and does not authorize changing the
open project. This probe has stub coverage; native host verification is separate.
