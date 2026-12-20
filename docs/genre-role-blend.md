# Genre role drafts

The catalog follows the chapter labels in the [user-provided video](https://www.youtube.com/watch?v=Fcsvn9B69Tw).
The rhythm, tempo, sound, and arrangement notes are original production
starting points, not a transcript of the video or genre definitions.

`fl_list_genre_profiles` lists 26 profiles for the 24 chapter labels: Bounce
House and Slap House have separate bass approaches, and Breakbeats and Drum and
Bass have separate timing references. Mood/format labels such as Sadboi and EDM
Remix do not force a tempo or drum grid. `fl_plan_genre_blend` keeps everything
editable and produces no audio, FL project, arrangement, or genre classification.

## Use

Supply an anchor, an explicit project BPM, and up to four optional secondary
influences. Assign any of five roles to a named influence; unassigned roles use
the anchor. Secondary styles are not automatically applied or averaged.

```json
{
  "anchor": "deep house",
  "project_bpm": 123,
  "secondary": ["melodic dubstep", "trouse"],
  "role_sources": {"harmony": "melodic dubstep", "texture": "trouse"}
}
```

This returns the anchor drum grid and bass, a Melodic Dubstep harmony draft, and
a Trance House texture draft. A warning may flag that the influence's tempo or
rhythm differs; borrowing a texture or chord is still valid. Keep one primary
kick/snare grid or separate contrasting grids by section. All ranges can be
ignored on purpose after hearing a useful result.

The optional one-bar drum reference is a four-beat, 16-step grid with one-based
indices. At 140 BPM, a beat-3 half-time groove can be counted at 70 without
changing project BPM. At 174 BPM, DnB can be listened to at an 87 BPM count,
while its fast two-step grid retains snares on 2 and 4. The planner computes an
eight-bar duration at the explicit project BPM in both cases. It does not
estimate the source tempo, automatically time-stretch anything, or claim that
a nominal timing match is musically convincing.

Start by auditioning eight bars; verify downbeats, level-match the A/B, then
change one role at a time before building a full arrangement.

## From a plan to editable FL Studio notes

Use `fl_export_genre_midi` with the same palette arguments plus `tonic`,
`mode` (major or minor), `bars` (4, 8, or 16), and a new `output` ending
in `.mid`. The export is an original sketch with four named musical parts:
drums (GM channel 10), bass, harmony, and texture. The file carries the requested
tempo and 4/4 meter. No project is opened or edited by the MCP call.

For a controlled comparison, export these two sketches to different paths:

| Setting | A | B |
| --- | --- | --- |
| Anchor | Deep House | Deep House |
| Secondary | Melodic Dubstep | Melodic Dubstep |
| Tempo, key, length | 123 BPM, A minor, eight bars | Same |
| Role override | None | `{"harmony": "melodic dubstep"}` |

In this comparison, the drum, bass and texture notes are identical. The harmony
changes from short seventh-chord figures to sustained voicings with an upper
note. Use identical instruments and match the playback levels to judge the
musical difference, not the mix. The MIDI uses a small set of reusable musical
patterns, not 26 finished genre presets; genres may share some starting patterns.

In FL Studio, open **File > Import > MIDI file**, **Start new project**, and
**Create one channel per track**. Open a fresh project for each side, not your
working song. FLEX is useful for a rough preview; replace its default sounds
with your production instruments and assign a drum kit. Imported notes appear
in the Channel Rack as an editable pattern; place that pattern in the Playlist
to arrange or render it. [Image-Line MIDI import guide][midi-import]

The export does not import MIDI for you, load production patches, apply plugin
automation, or build the full song. Sadboi and EDM Remix require an explicit
rhythm source for drums. Hardstyle intentionally leaves the bass lane empty
when the pitched kick tail is meant to supply the low end.

[midi-import]: https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/automation_midiimport.htm

## Write the progression and lead, not just the genre

Add an optional `progression` with one chord per bar (the list repeats when it
divides the total length). Each chord takes a scale `degree` from 1–7 and a
`color`: profile, triad, seventh, add9, sus2, sus4, major, minor, maj7, or min7.
An optional `bass_degree` lets the bass hold a pedal note under a chord change.
For example, in A minor try Am(add9) → Fmaj7/A → C(add9) → Gsus4. In the tool,
those are degrees 1, 6 with bass degree 1, 3, and 7. Major/minor and maj7/min7
can deliberately change the local chord quality instead of silently changing
the project key.

Turn on `voice_leading` to choose nearby inversions and avoid unnecessarily
large jumps in the top chord voice. Use `melody` to add exact note pitches
(`midi`), starts (`beat`, zero-based quarter-note beats), `duration` in beats,
and optional MIDI `velocity`. The lead comes in on its own editable fifth
channel, not flattened into the pad. Start with a small recurring motif and
change its last phrase instead of adding notes to every bar. An example lead
entry is `{"beat": 2.5, "duration": 1.25, "midi": 76, "velocity": 88}`.

Audition the MIDI across the loop boundary. Voicing and routing are separate:
keep the lead, chord bed, texture, and sub independently adjustable when
assigning instruments. Moving voices mechanically does not test the emotional
effect, and original full-song arrangement is still a separate step.


## Beyond the loop: write an editable section form

Pass `sections` to `fl_export_genre_midi` for an 8–128 bar draft. Each
section has a `kind` (`intro`, `groove`, `breakdown`, `build`, `drop`,
or `outro`), a length `bars`, an optional `label` and optional
`mute_roles`. The section lengths must add up to the requested `bars`.
For example, 8 intro + 8 groove + 8 breakdown + 8 build + 16 drop + 8
breakdown + 8 outro makes a 64-bar, two-minute draft at 128 BPM.

The breakdown drops the generated drums and bass. The build replaces the
backing snare with a progressively denser roll, holds back the kick and
bass, and leaves a half-beat gap in the generated arrangement. The drop
restores the rhythm. A role can also be muted for a particular section.
Harmony's bar position and smooth inversions remain continuous across
sections. Explicit lead notes are kept at the supplied beats, even through
the backing gap. The producer chooses the melody, patches, layered kick,
FX transitions and final levels.

The exported SMF has one conductor track with section markers and a note
track per role. Compact stdio produced the 64-bar draft. On macOS FL Studio
26.1.7, File → Import → MIDI, **Start new project** and **Create one channel
per track** loaded the five named parts at 128 BPM in one editable pattern.
This does not create individual native Playlist patterns, guarantee that the
host preserves MIDI markers, or assign production-ready patches.

### Verify the import is actually arranged

`fl_inspect_saved_playlist` separates placed Playlist clips from populated
patterns that are not on the timeline. On the saved 64-bar Afterimage import,
it found pattern 1 populated but no placed clips. That is an editable MIDI
import, not a production-ready 64-bar Playlist. The read-only check accepts
the observed redundant tick-zero 4/4 marker. Existing write tools retain
their stricter project checks.

### Export independently editable MIDI sections

Run `fl_export_marked_midi_sections` on a note-only type-1 MIDI export with
bar-aligned section markers, fixed tempo and 4/4. Use a new folder. It makes
one MIDI file per section, with local notes starting at beat zero as
applicable, and writes exact Playlist bar numbers to `arrangement.json`.
If a note spans a marker, its two sections stay together by default so the
note is not retriggered; `merge_sustains=false` refuses that split instead.
Tempo changes, ambiguous overlaps, and controller or patch data are rejected.

On the 128 BPM Afterimage score, the tool reproduced all 909 original note
events (paired start and release) across seven files, five named parts and 64
bars. The intended placements are bars 1, 9, 17, 25, 33, 49, and 57. Use the
per-track note counts to distinguish intentional empty lanes from missing
imports. Keep the same instrument for each role. The bundle verifies original
note performance when the sections are placed at those offsets, not that FL
has actually imported or placed them, or preserved each host track mapping.

### Place imported native patterns (offline qualification)

`fl_place_saved_note_patterns` previews one to 24 already populated, unplaced
native note patterns against a separate neutral native Pattern Clip donor.
Provide each pattern ID, one-based start bar, bar count, and Playlist track.
The tool rejects an occupied range, duplicate placement of a pattern, and any
placement shorter than its final note. Only the Playlist event changes in
the new sibling FLP; mixer settings, markers, and all note events stay intact.

An offline MCP proof placed Afterimage's existing pattern 1 at bar 1 on track
1, for 24,576 project ticks (64 bars at 96 PPQ). The saved file re-parsed with
all 909 note events intact and no unplaced note pattern. It is still **one**
continuous native pattern. The section MIDI pack can supply separate patterns
once imported. This proof does not qualify native reopen, audio playback, or
automatic creation of new patterns and plugin assignments.
