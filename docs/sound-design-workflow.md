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
