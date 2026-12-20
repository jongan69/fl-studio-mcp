"""Editable, deterministic genre references for arranging music; no DAW writes."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

ROLES = ("drums", "bass", "harmony", "texture", "arrangement")
CHAPTER_SOURCE = "https://www.youtube.com/watch?v=Fcsvn9B69Tw"


@dataclass(frozen=True)
class Profile:
    label: str
    bpm: tuple[int, int] | None
    feel: str
    drums: str
    bass: str
    harmony: str
    texture: str
    arrangement: str


# All production advice below is original starting-point guidance, not a transcript.
PROFILES = {
    "classic-house": Profile(
        "Classic House",
        (116, 130),
        "four_floor",
        "Start with a four-kick bar, clap on 2/4 and swung offbeat hats.",
        "Leave each kick its own pocket; try a short syncopated bass answer.",
        "Try jazzy ninths, piano stabs or a short soulful motif.",
        "Use dry percussion against one warm chord or vocal layer.",
        "Bring in bass after the groove establishes; use a short vocal break.",
    ),
    "tech-house": Profile(
        "Tech House",
        (121, 132),
        "four_floor",
        "Use a tight clap and sparse ghost percussion around the kick.",
        "Use one rhythmic low note or motif; shorten the release around the kick.",
        "Keep a small repeating hook instead of dense changes.",
        "Try one dry found sound or clean spoken chop with room for the drums.",
        "Change a fill or mute every phrase; keep the main groove stable.",
    ),
    "progressive-melodic-house": Profile(
        "Progressive / Melodic House",
        (118, 130),
        "four_floor",
        "Keep steady kick and hats; make fills announce section changes.",
        "Build motion with octave changes or filter development, not constant notes.",
        "Try a repeating minor chord cycle or slowly opening arpeggio.",
        "Evolve pads/stereo texture over several phrases.",
        "Use a longer build, a clear release and a contrasting second peak.",
    ),
    "big-room": Profile(
        "Big Room",
        (125, 135),
        "four_floor",
        "Use emphatic downbeats and a deliberate empty pickup before impact.",
        "Let each kick and its tail own low-end space before adding bass.",
        "Try a simple bold motif with large rests.",
        "Separate a dry center lead from wide ambience.",
        "Try a contrasting break, one direct build and an uncluttered drop.",
    ),
    "tropical-house": Profile(
        "Tropical House",
        (95, 122),
        "four_floor",
        "Use a soft four-kick groove or lighten the verse percussion.",
        "Use a round bass with longer but controlled release.",
        "Try bright, relaxed pluck phrases and clear functional changes.",
        "Use short mallet or pluck color rather than stacking lead layers.",
        "Let the melody emerge early; keep the drop open and light.",
    ),
    "bounce-house": Profile(
        "Bounce House",
        (125, 145),
        "four_floor",
        "Contrast four kicks with upbeat stabs and crisp fills.",
        "Try a short offbeat bass pulse with space on each kick.",
        "Use a simple two-note riff or syncopated chord stab.",
        "Keep the attack bright and the tail short.",
        "Make the call and response obvious at the drop.",
    ),
    "slap-house": Profile(
        "Slap House",
        (115, 130),
        "four_floor",
        "Use a steady kick with a sparse clap and hat pattern.",
        "Build around a short, plucky sub/mid bass response, not a constant buzz.",
        "Try a minor loop with a clear vocal lead.",
        "Keep the bass transient and vocal center distinct.",
        "Expose the vocal motif in the break; answer it with bass in the drop.",
    ),
    "deep-house": Profile(
        "Deep House",
        (112, 126),
        "four_floor",
        "Use a restrained kick, swung top loop and soft 2/4 backbeat.",
        "Keep bass round and syncopated, with low-end headroom.",
        "Try sevenths, ninths or a sustained chord bed.",
        "Favor warm keys, room tones and subtle filter movement.",
        "Develop the pocket gradually; avoid requiring a huge riser.",
    ),
    "electro-house": Profile(
        "Electro House",
        (124, 135),
        "four_floor",
        "Use a firm four-kick grid and accented transition fills.",
        "Try syncopated distorted mid-bass above a distinct sub layer.",
        "Leave room for an aggressive riff; try a sparse progression.",
        "A/B a clipped synth against a cleaner voice at matched level.",
        "Use short rhythmic contrast between riff answers.",
    ),
    "pop-house": Profile(
        "Pop House",
        (105, 130),
        "four_floor",
        "Keep the verse light; strengthen the kick and clap for the chorus.",
        "Support the vocal rhythm with simple clean bass notes.",
        "Use a chorus hook and familiar chord movement.",
        "Make the vocal intelligible before adding stereo hooks.",
        "Try verse, lift and hook; avoid making the intro longer than needed.",
    ),
    "classic-trance": Profile(
        "Classic Trance",
        (132, 146),
        "four_floor",
        "Start with strong steady kick and repeating offbeat hats.",
        "Use an offbeat or rolling bass with clear kick clearance.",
        "Try a sustained progression and an unfolding lead arpeggio.",
        "Build wide pads behind a focused lead.",
        "Give the break time to establish the lead before rebuilding.",
    ),
    "progressive-trance": Profile(
        "Progressive Trance",
        (125, 139),
        "four_floor",
        "Build steady percussion in layers; reserve large fills for transitions.",
        "Use a pulsing bass line with gradual filter or envelope variation.",
        "Use repeating harmonic movement that can open over long phrases.",
        "Build atmosphere and arpeggios gradually.",
        "Test a longer rise with one clean peak, then DJ-friendly release.",
    ),
    "trouse": Profile(
        "Trance House (Trouse)",
        (122, 136),
        "four_floor",
        "Keep the house grid; use trance-style builds sparingly.",
        "Keep a grounded house groove under faster lead subdivisions.",
        "Borrow a trance arp or lift without replacing the entire groove.",
        "Contrast focused kick with wide melodic swells.",
        "Hold the groove through most of the song; choose one obvious lift.",
    ),
    "psytrance": Profile(
        "Psytrance",
        (135, 155),
        "four_floor",
        "Start with a constant kick and tight short percussion.",
        "Try three short sixteenth bass notes after each kick; check phase and decay.",
        "Keep tonal changes sparse while the bass rhythm establishes itself.",
        "Use evolving gated sweeps and short stereo highlights.",
        "Create variation with controlled density shifts; protect the kick/bass pulse.",
    ),
    "tribal-circuit": Profile(
        "Tribal Circuit",
        (123, 136),
        "four_floor",
        "Layer syncopated tom/conga-like accents around a steady kick.",
        "Leave a frequency pocket for low percussion and check mono.",
        "Try a short call or chord accent over the percussion.",
        "Contrast dry hand-percussion-style layers with a wider vocal.",
        "Use percussion-first build and phrase changes without overcrowding.",
    ),
    "melodic-circuit": Profile(
        "Melodic Circuit",
        (122, 136),
        "four_floor",
        "Keep circuit kick energy but let percussion yield to the hook.",
        "Use steady bass that does not compete with tom fills.",
        "Try vocal-oriented chord movement with a memorable response.",
        "Use a wide melodic answer behind a clear center vocal.",
        "Bring the melodic peak back with variation in the final phrase.",
    ),
    "disco-house": Profile(
        "Disco House / Nu-Disco",
        (110, 129),
        "four_floor",
        "Try steady kick, live-feeling hats and small timing variation.",
        "Use a guitar-like or octave bass rhythm that answers the kick.",
        "Try chords with a funk rhythm or string stabs.",
        "Use short brass/string/guitar colors, keeping transients clear.",
        "Build from a loop and let small arrangement changes carry momentum.",
    ),
    "dubstep-brostep": Profile(
        "Dubstep / Brostep",
        (136, 154),
        "half_time",
        "At 140 project BPM try a snare on beat 3 for a 70 BPM perceived pulse.",
        "Alternate mid-bass answers while maintaining a simpler sub.",
        "Try tension in the break and sparse pitched answers at the drop.",
        "A/B growl or FM colors at matched level; leave space between them.",
        "Use distinct bass calls and an audible pickup into the second drop.",
    ),
    "melodic-dubstep": Profile(
        "Melodic Dubstep",
        (132, 151),
        "half_time",
        "Use a half-time backbeat with room for chord transients.",
        "Keep sub simpler than the wide chord layer; check kicks against it.",
        "Try a lifted progression with a clearly voiced melody.",
        "Build width in upper voices; preserve a focused center.",
        "Establish the melody before the drop, then answer with a variation.",
    ),
    "sadboi": Profile(
        "Sadboi",
        None,
        "unspecified",
        "Choose a grid intentionally; do not infer a backbeat from mood alone.",
        "Keep the bass under the story; let long notes breathe.",
        "Try bittersweet voicing, suspension or a restrained descending line.",
        "Put close vocal/detail against a contrasting wide atmosphere.",
        "Keep an exposed phrase before the biggest dynamic lift.",
    ),
    "edm-remix": Profile(
        "EDM Remix",
        None,
        "unspecified",
        "Choose the grid from a named anchor; measure vocal alignment to it.",
        "Assign kick and sub roles before borrowing drop sounds.",
        "Preserve or deliberately reinterpret the source harmony after checking key.",
        "Separate the recognizable source hook from the new production layer.",
        "Keep the source phrase/pickup intact and test one eight-bar drop first.",
    ),
    "breakbeats": Profile(
        "Breakbeats",
        (110, 147),
        "breakbeat",
        "Use displaced kicks and a breakbeat snare/backbeat rather than four-floor.",
        "Follow the broken groove without doubling every kick or ghost hit.",
        "Try sampled chord chops or a concise repeated idea.",
        "Use one break texture plus clean transients where needed.",
        "Let one fill signal each phrase; check edits against the break loop.",
    ),
    "drum-and-bass": Profile(
        "Drum and Bass",
        (160, 185),
        "dnb",
        "At 174 BPM, test two-step snares on beats 2/4, not a single snare on 3.",
        "Let the sub speak in longer shapes below fast percussion.",
        "Use a repeatable progression or riff that survives the fast grid.",
        "Layer breaks or hats selectively; compare at equal loudness.",
        "Try an intro, confident drop and smaller break before a second variation.",
    ),
    "future-house": Profile(
        "Future House",
        (120, 132),
        "four_floor",
        "Keep four on the floor with a clear offbeat before the bass answer.",
        "Use a rubbery short envelope and let the kick through.",
        "Try call-and-response chord/bass hits or a compact hook.",
        "Contrast a tight mid-bass hit with short stereo delays.",
        "Test the hook at the drop before adding fills and transition layers.",
    ),
    "trap": Profile(
        "Trap",
        (130, 165),
        "half_time",
        "Use a beat-3 half-time snare and selected hat rolls or triplets.",
        "Tune the 808, check glide overlaps and leave room around the kick.",
        "Try sparse repeating note shapes with purposeful empty beats.",
        "Use brief percussion colors rather than filling every subdivision.",
        "Let a small fill preview the next phrase; preserve a clean vocal pocket.",
    ),
    "hardstyle": Profile(
        "Hardstyle",
        (145, 165),
        "four_floor",
        "Use a strong four-kick grid with intentional changes of kick character.",
        "Treat the pitched kick tail as bass first; adding a sub can muddy it.",
        "Use a direct lead theme with room for kick-tail pitch.",
        "Contrast clear attacks with wide leads; monitor tail overlaps.",
        "Build tension toward a focused climax and use breaks for contrast.",
    ),
}

ALIASES = {
    "house": "classic-house",
    "progressive-house": "progressive-melodic-house",
    "melodic-house": "progressive-melodic-house",
    "trance-house": "trouse",
    "disco-house-nu-disco": "disco-house",
    "nu-disco": "disco-house",
    "dubstep": "dubstep-brostep",
    "brostep": "dubstep-brostep",
    "drum-n-bass": "drum-and-bass",
    "drum-bass": "drum-and-bass",
    "dnb": "drum-and-bass",
    "breakbeat": "breakbeats",
    "melodic-progressive-house": "progressive-melodic-house",
    "trance-house-trouse": "trouse",
}

GRIDS = {
    "four_floor": {"kick": [1, 5, 9, 13], "snare_or_clap": [5, 13], "hat": [3, 7, 11, 15]},
    "half_time": {"kick": [1, 7, 12], "snare_or_clap": [9], "hat": [1, 3, 5, 7, 9, 11, 13, 15]},
    "breakbeat": {"kick": [1, 7, 11], "snare_or_clap": [5, 13], "hat": [3, 8, 11, 16]},
    "dnb": {"kick": [1, 11], "snare_or_clap": [5, 13], "hat": [3, 7, 11, 15]},
}


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")


def _profile(name: str) -> str:
    slug = _slug(name)
    if slug in {"breakbeats-drum-and-bass", "breakbeats-drum-bass"}:
        raise ValueError("Choose Breakbeats or Drum and Bass; their drum grids differ")
    if slug == "bounce-house-slap-house":
        raise ValueError("Choose Bounce House or Slap House to specify the bass approach")
    key = ALIASES.get(slug, slug)
    if key not in PROFILES:
        raise ValueError(f"Unknown style {name!r}; use fl_list_genre_profiles")
    return key


def list_genre_profiles() -> dict:
    """List editable production profiles, tempo reference windows and grid families."""
    return {
        "chapter_source": CHAPTER_SOURCE,
        "profiles": [
            {"id": key, "style": p.label, "typical_project_bpm": p.bpm, "grid_family": p.feel}
            for key, p in PROFILES.items()
        ],
        "note": "Reference windows and guidance are starting points, not genre rules.",
    }


def plan_genre_blend(
    anchor: str,
    project_bpm: float,
    secondary: list[str] | None = None,
    role_sources: dict[str, str] | None = None,
) -> dict:
    """Plan editable role choices for an explicit BPM and named musical influences.

    Roles are drums, bass, harmony, texture, and arrangement. Unassigned roles
    retain the anchor. Supports inspection only; never writes FL or audio.
    """
    if not math.isfinite(project_bpm) or not 40 <= project_bpm <= 240:
        raise ValueError("Set a finite project BPM from 40 to 240")
    if len(secondary or []) > 4:
        raise ValueError("Choose at most four secondary influences")
    base = _profile(anchor)
    sides = [_profile(x) for x in secondary or []]
    if len(set([base, *sides])) != 1 + len(sides):
        raise ValueError("Anchor and secondary influences must be distinct")
    palette = [base, *sides]
    assignment = dict.fromkeys(ROLES, base)
    for role, name in (role_sources or {}).items():
        if role not in ROLES:
            raise ValueError(f"Unknown role {role!r}; choose from {', '.join(ROLES)}")
        key = _profile(name)
        if key not in palette:
            raise ValueError("Role sources must be named in anchor or secondary")
        assignment[role] = key
    drums = PROFILES[assignment["drums"]]
    warnings = []
    if drums.feel == "unspecified":
        warnings.append("Drum grid unspecified: name a rhythmic influence and assign it to drums.")
    for key in palette:
        profile = PROFILES[key]
        if profile.bpm and not profile.bpm[0] <= project_bpm <= profile.bpm[1]:
            lo, hi = profile.bpm
            warnings.append(
                f"{profile.label}: {project_bpm:g} BPM sits outside its {lo}–{hi} BPM "
                "starting window. Keep your chosen tempo; check subdivision and phrase fit."
            )
        if key != base:
            anchor_feel = PROFILES[base].feel
            if (
                anchor_feel != "unspecified"
                and profile.feel != "unspecified"
                and anchor_feel != profile.feel
            ):
                warnings.append(
                    f"{profile.label}: {profile.feel} differs from the anchor's {anchor_feel}; "
                    "pick one primary kick/snare grid or use separate sections."
                )
    if assignment["bass"] != assignment["drums"]:
        bass = PROFILES[assignment["bass"]]
        if bass.feel not in ("unspecified", drums.feel):
            warnings.append(
                f"Bass and drum feels differ ({bass.feel} vs {drums.feel}). "
                "Check note starts and kick/sub clearance before arranging."
            )
    grid = GRIDS.get(drums.feel)
    pulse = project_bpm / 2 if drums.feel == "half_time" else project_bpm
    if drums.feel == "dnb":
        warnings.append("An optional half-speed listening count does not change the DnB grid.")
    return {
        "kind": "editable_arrangement_draft",
        "anchor": base,
        "secondary": sides,
        "project_bpm": project_bpm,
        "drum_grid_family": drums.feel,
        "working_count_bpm": pulse if grid else None,
        "optional_half_speed_listening_count_bpm": project_bpm / 2 if drums.feel == "dnb" else None,
        "grid": {part: list(steps) for part, steps in grid.items()} if grid else None,
        "grid_format": "One 4/4 bar, 16 steps, one-based positions; optional swing not baked in.",
        "eight_bar_seconds": 8 * 4 * 60 / project_bpm,
        "roles": {
            role: {"profile": key, "draft": getattr(PROFILES[key], role)}
            for role, key in assignment.items()
        },
        "warnings": warnings,
        "audition": [
            "Verify the source downbeat and phrase length independently of perceived pulse.",
            "Audition eight bars and compare level-matched versions with one role change.",
            "Check transitions, vocal room, mono and kick/sub clearance before building out.",
        ],
    }


def register_genre_tools(mcp):
    from fl_studio_mcp.tools.genre_midi import export_genre_midi
    from fl_studio_mcp.tools.midi_sections import export_marked_midi_sections

    mcp.tool(name="fl_export_genre_midi")(export_genre_midi)
    mcp.tool(name="fl_export_marked_midi_sections")(export_marked_midi_sections)
    mcp.tool(name="fl_list_genre_profiles")(list_genre_profiles)
    mcp.tool(name="fl_plan_genre_blend")(plan_genre_blend)
