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
