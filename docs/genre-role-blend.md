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
