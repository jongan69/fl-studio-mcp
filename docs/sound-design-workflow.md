# A producer's sound-design loop

An interview reference suggested a useful acceptance test, not a particular
plugin preset or a finished track to copy:

| Interview moment | Product requirement |
| --- | --- |
| 0:00–0:32: talks about signal paths and phase cancellation | Expose dry/wet listening, polarity, phase and delayed copies as concrete decisions. Do not imply all DSP is just a delay, or equate phase with polarity. |
| 0:36–0:51: a consistent scientific identity runs through sounds and the release | Let a producer save a sound family and recall its variants instead of starting from a blank prompt for each track. |
| 1:01–1:35: turns a glitch texture and a saw into something new using ring modulation and convolution | Treat the source, modulation, and effect chain as separate editable stages. Compare dry, modulated and processed takes while keeping the original. |
| 1:35–1:51: iterates on how the sound is processed | Make the next change simple: one variable at a time, short equal-length previews, then recall the winner. Do not substitute parameter dumps for listening. |

The clip explains a concept; it does not demonstrate specific FL Studio controls,
preset names, or the full production of a track.

## First auditable working slice

`fl_preview_sound_chain` takes a local texture, a local impulse response, a start
time and a short excerpt. Carrier pitch and the wet blend are the only creative
controls in this first tool. It creates three equal-length float WAVs with the
same source, input headroom and padded tail: dry, ring modulation, and convolution
blend. It keeps a recipe with input/output digests and peak/loudness measurements.
When loudness is measurable, the receipt suggests attenuation-only audition gains;
it does not bake gains into the previews. No files or DAW settings are overwritten. Supply audio and impulse responses
you have permission to use. FFmpeg needs `aevalsrc`, `amultiply` and `afir`.

To compare ideas, hold source and duration fixed. For example, try 110 vs 165 Hz
with the same wet mix before exploring short versus long impulse responses. Listen
at matched levels and keep the variation that behaves well against the track.
A measurement isn't a substitute for listening. The WAVs are audition artifacts,
not FL VST presets, a plugin graph, or an automated sound-design decision.

## Native acceptance target

The next milestone is a disposable FL project with an explicitly selected plugin
and parameter map, preview/audition of one parameter change, routing to a named
FX send, save/reopen with the same state, and a verified render. Check loudness
matched A/B, leave the dry layer untouched, and flag missing presets or unknown
plugin state rather than guessing. Do not call the workflow native until that
instrument, routing and state have been read back from FL.

## Build an original instrument from separate layers

`fl_export_synth_voice` writes a new 48 kHz, 24-bit WAV with a precise
MIDI root, beat-based duration, and attack/release. Choose `sub`, `saw` or
`wub`, or supply a stack of one to four sine, saw, square or triangle
oscillators with individual levels, semitone offsets, cents and pan. The wub
moves upper harmonics at a chosen beat division rather than applying a volume
gate. Use the manifest-like tool result to recreate the exact voice later.

1. Start with a centered sine sub (e.g., MIDI 33 = 55 Hz) and verify it in mono.
2. Put the moving layer one octave up to start (e.g., MIDI 45), then try a
   one-beat or half-beat wobble. Compare while keeping key and duration fixed.
3. Use the dry/ring/convolution tool on a separate glitch or percussion texture.
   Keep the sub out of the convolution send while shaping the upper layer.
4. In FL, load the samples in separate Sampler channels and explicitly set the
   root note to match the MIDI number from the receipt. Audition the same
   note and check the pitch before writing the full line.

The following are Image-Line alternatives for building the same functions as
editable synthesis inside FL. The interview names methods, not these plugins.

| Goal | Native starting point |
| --- | --- |
| Mono sub or detuned saw | [3x Osc][osc], with a sine sub in its own channel and two detuned saw voices in another. |
| Synthesized ring-mod bass | [Sytrus][sytrus] RM matrix, with only the intended carrier routed to the output. A stock operator is not the same as the artist's sampled input. |
| Convolution on texture | [Fruity Convolver][convolver] on a separate texture send, with an owned impulse response and the direct signal left intact. |

This tool bakes the oscillator stack into a sample. It does not load the plugins
listed above or create a native automation clip, and the oscillator model does
not emulate the filters, distortion, unison, or state of any VST.

[osc]: https://www.image-line.com/fl-studio-learning-content/fl-studio-online-manual/html/plugins/3x%20Osc.htm
[sytrus]: https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/plugins/Sytrus.htm
[convolver]: https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/plugins/Fruity%20Convolver.htm

## Edit a loaded native patch without guessing its controls

Use `fl_find_plugin_controls` (for example, search for `filter cutoff lfo speed`
in a loaded Sytrus) to get exact control names, indices, normalized values, and
FL's displayed units. Search returns a short page; on very large plugins the
search is limited to the first 2,048 parameters.

Use `fl_edit_loaded_patch` with the exact plugin name, channel or mixer slot,
and one to eight parameter indices, names and values. With the transport
stopped, the first call only previews. Repeat the same arguments with its
short-lived token to apply. Changing the project invalidates the preview.
Commit rechecks identity, mapping and values and verifies readback. If a
plugin quantizes a requested value differently, the tool attempts to restore
the original patch; stop and inspect if the reported outcome is unknown.
To undo a successful edit deliberately, preview a new edit with the original
values in the receipt. Do not use this workflow while swapping instances or
patches outside the bridge. FL does not provide a persistent instance ID here.

Verified in desktop FL Studio: disabling the second and third oscillator
mixes to isolate the first oscillator in a fresh 3x Osc; changing Sytrus
modulation X; independently reading back and restoring both; then saving and
reopening a scratch project and rejecting the old token. Sytrus's exposed
controls include modulation, unison, and filter LFO controls; this does not
qualify the RM matrix cells, Convolver IR loading, or native automation clips.
An editable native patch still needs to be loaded and its sound auditioned.


## Verify a native same-note replacement

`fl_verify_saved_note_transfer` compares one native 26.1.7.5421 pattern
lane in two saved FLPs at the same PPQ. Specify each pattern ID and
zero-based global channel ID. It compares all note bytes except the rack
channel field, and reports a documented [MIDI import marker][notedata]
difference separately. It does not treat changed note color, key, timing or
velocity as an exact copy, or verify synth state or audible pitch.

A 16-bar, 136-BPM test used the publisher-supplied MIDI from
[Producer Space][producer]. We copied the two four-note lanes to two manually
loaded 3x Osc instances, muted the placeholders, and programmed the live
oscillator mix, pitch, panning and detune via guarded MCP edits. One source
lane matched every non-routing byte; the other differed only in the MIDI
import marker. The muted placeholders rendered to silence. The new layers
and direct knobs persisted after reopening, and the stereo sum of the
layer renders agreed with the Master within one PCM16 step.

The first render revealed that matching FL note numbers did **not** match the
required audible register. After tuning the oscillators down, a split
native WAV showed the centered sub alternating 55 Hz and about 43.6 Hz.
The detuned saw pair sat one octave above, ±5 cents and panned to
different sides. The 1,245,176-frame in-context A/B used the native bounce
with an explicit −11.49 dB replacement gain to match the removed bass RMS,
then attenuation-only mix gains to compare at −17.31 LUFS. The true peak
of the replacement mix was −4.84 dBTP. These checks qualify the editable
notes-to-render workflow for this source, not unattended patch loading,
artifact-free separation or listening approval.

[notedata]: https://pyflp.readthedocs.io/en/latest/_modules/pyflp/pattern.html
[producer]: https://producerspace.com/license

### Native external-audio ring modulation

Under FL Studio 26.1.7.5421 on macOS, a 700 Hz Audio Clip on the Frequency
Shifter's own insert and a 1,100 Hz Audio Clip on a second insert yielded
400 and 1,800 Hz at equal levels on the wet output. Muting either Audio Clip
produced digital silence on the wet output and Master. The result was not the
plug-in's internal 200 Hz oscillator (which would give 500 and 900 Hz).

In a scratch project, select **Ring Mod** in Frequency Shifter. Connect the
modulating mixer track to the effect's track as a **sidechain** (no audible
send), and remove its direct Master route to audition wet only. Right-click
Frequency Shifter's **Sidechain** selector and select that mixer track. With
only one eligible route in the test project, End then Return selected it.
Set the plug-in fully wet and disable unrelated sends and master effects for the test.
Do not treat a silent mixer route alone as evidence the plug-in has selected it.

Use `fl_verify_ring_mod_render` with the three separate PCM bounces of the
same bus and length: both known steady tones, carrier muted, and modulator
muted. It checks sidebands, bleed, and both nulls. It neither writes live routes
nor initializes the native plug-in. The tone proof does not qualify arbitrary
musical sources, a native convolution chain, or automated plug-in setup.

### Native Playlist automation

First create and bind a native Automation Clip inside FL Studio. For a mixer
fader, move it and choose [Tools → Last tweaked → Create automation
clip](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/menu_tools.htm).
Verify the target in the Automation Editor's **Target links**. Save and identify
the automation channel ID with `fl_inspect_saved_playlist`.
`fl_set_saved_automation_end` previews one normalized endpoint change; supplying
the preview hash and a new sibling `.flp` writes that change without modifying
the source. The current guard is FL Studio 26.1.7.5421, fixed 4/4, one placement,
one recognized existing link, and one untrimmed, ungrouped, zero-tension
two-point envelope. This does not write new clips or route arbitrary targets,
and normalized values are not dB.

On the native Mac qualification, a flat Insert 2 fader envelope rendered with
a steady 2,563 PCM16 peak. Changing only the final point to zero yielded
peaks of 2,393, 1,606, 774, 310 and 52 across the two-second bar, while the
sidechain-only Insert 3 stayed at 9,499. The project reopened and re-saved in
FL Studio without losing the endpoint, binding events or clip coordinates.
A separate toggle envelope displayed the new curve, but didn't mute the
carrier in the tested offline render; don't generalize continuous fader
qualification to all linked parameters.

### Use a real synth performance as the carrier

`fl_preview_sound_chain` accepts an optional `carrier_wav` rendered from the
same timeline start and with the same exact file length and sample rate as
the texture. Use a separate aligned WAV with an evolving saw patch, chord,
or pitch automation rather than a fixed frequency. Do not supply
`carrier_hz` at the same time. The dry, ring-only and convolution-blend
previews remain separate, and the receipt binds both the carrier and IR.

A local MCP proof used the isolated native 3x Osc saw from the Trance 005
qualification and an original glitch texture. Changing only the three-tap
IR produced two different FX bounces, with byte-identical dry and ring
stages. Playback copies both measured −25.29 LUFS and −2.36 dBTP. The carrier
was rendered in FL Studio; ring modulation and convolution in this comparison
were offline DSP, not native plugin changes.

### Fingerprint a custom impulse from split renders

`fl_verify_custom_impulse_ab` checks a sparse authored impulse probe, dry
and wet splits for A and B, and the two original sparse IRs. Use aligned
44.1 kHz PCM16 files, zero or known integer host latency, no master effects,
and two distinct sparse IRs. It checks the entire return waveform against
the expected convolution, rejects a swapped IR (even if only the gain is
different), and requires the dry splits to null within two PCM16 steps.
This is a controlled receipt, not an analysis of an arbitrary musical IR.

In the independent FFmpeg reference check, both matching fits measured
84.235 dB, while both swapped fits measured 1.411 dB, and both dry splits
nulled exactly. Passing this offline reference verifies the checker.
Recording and qualifying the same proof from two saved/reopened Fruity
Convolver settings remains separate.

### A qualified saved Convolver impulse relink

`fl_relink_saved_convolver_impulse` has an intentionally narrow macOS 26.1.7
qualification. It recognizes one exact preloaded Fruity Convolver scratch
state and changes only the serialized impulse reference in a fresh sibling
FLP. It refuses an unknown or ambiguous state and previews the exact WAV
digest. It is not arbitrary plugin loading or live reassignment.

Two different authored impulses loaded from the generated native FLPs.
Split renders both matched their intended IR at 85.63 dB fit SNR, versus
1.411 dB against the swapped IR, and the dry inputs matched sample for sample.
The first case was then saved natively, reopened, and produced exactly the
same wet audio. A different absolute drive path of 126 bytes for the second
IR also produced exactly the same wet audio as its shorter-path case.
Only verified all-zero export padding after the probe was removed for the
aligned A/B. The MCP output for the longer path matched the native-tested
candidate byte for byte. New presets and plugin states, different FL
versions and an end-to-end musical host chain remain
separate qualifications.

For a project package that already contains the IR as a real sibling WAV, set
`sibling_relative=true` to store only its basename. Parent paths, symlinks and
macro references are not accepted in this mode. Combine it with relative Audio
Clip WAVs in the same folder, then check an actual relocated native render.
The clean-room test opened the package from a different volume and folder
than its source. The dry and wet splits, silent control, and Master all matched
the original 88,430 stereo frames sample for sample. This verifies that
scratch package without claiming that arbitrary VST assets travel with FLPs.

### Layer a reviewed phrase on an existing generator

`fl_layer_saved_pattern_notes` previews and copies the complete note
performance from a source generator lane into an empty existing generator
lane in the same pattern. The preview token binds the project bytes, pattern
and both channel IDs. Apply only to a new sibling FLP. The operation leaves
plugin settings, all other patterns, placement, and all bytes outside the
selected note event and its container size unchanged. It does not transpose
or mute the source. Set octaves and blend explicitly in FL.

One offline replay regenerated all four destination notes on a 3x Osc lane,
reproducing the previously saved native qualification project byte for byte.
The generated copy also reopened and rendered all 16 bars in FL Studio
26.1.7. The two new 3x Osc inserts peaked at 11,367 and 11,268 PCM16;
both placeholders were exactly silent. Other generator combinations and
host versions remain untested.

### Select the sidechain in a pre-routed scratch template

`fl_select_saved_ring_sidechain` is deliberately narrower than live sidechain
setup. It previews and changes only the Frequency Shifter's native input
selector in a verified two-input scratch project. The input routes, plugin
state, and source dimensions are checked before writing a new sibling file.
It does not turn a normal send into a sidechain, change a Master route, load
a plugin, or silently fall back to the internal oscillator.

The one-byte change reopened in FL Studio and switched the 700 Hz carrier
from the internal 200 Hz modulation (500 and 900 Hz at −19.79 dBFS RMS) to
the external 1,100 Hz audio (400 and 1,800 Hz at −30.55 dBFS RMS). This is
a saved-template qualification, not permission to treat arbitrary mixer
layouts as equivalent. The native controls are documented by
[Image-Line](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/plugins/Frequency%20Shifter.htm).
