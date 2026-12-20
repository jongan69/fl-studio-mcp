import math

import pytest

from fl_studio_mcp.tools.genre_blend import ROLES, list_genre_profiles, plan_genre_blend


def test_all_profiles_have_every_role_and_are_deterministic():
    profiles = list_genre_profiles()["profiles"]
    assert len(profiles) == 26
    for profile in profiles:
        bpm_range = profile["typical_project_bpm"]
        bpm = sum(bpm_range) / 2 if bpm_range else 128
        args = (profile["id"], bpm)
        result = plan_genre_blend(*args)
        assert result == plan_genre_blend(*args)
        assert set(result["roles"]) == set(ROLES)
        assert all(v["draft"] for v in result["roles"].values())
        if result["grid"]:
            assert all(1 <= step <= 16 for steps in result["grid"].values() for step in steps)


def test_house_with_melodic_dubstep_harmony_does_not_change_the_drums_or_bpm():
    out = plan_genre_blend(
        "Deep House",
        123,
        ["Melodic Dubstep", "Trance House (Trouse)"],
        {"harmony": "melodic-dubstep", "texture": "trouse"},
    )
    assert out["project_bpm"] == 123
    assert out["working_count_bpm"] == 123
    assert out["roles"]["bass"]["profile"] == "deep-house"
    assert out["roles"]["harmony"]["profile"] == "melodic-dubstep"
    assert out["roles"]["texture"]["profile"] == "trouse"
    assert out["grid"]["kick"] == [1, 5, 9, 13]
    assert any("outside" in w for w in out["warnings"])
    assert any("differs" in w for w in out["warnings"])
    assert out["eight_bar_seconds"] == pytest.approx(1920 / 123)


def test_dubstep_half_time_and_dnb_half_speed_listening_are_not_the_same_grid():
    half = plan_genre_blend("Brostep", 140)
    dnb = plan_genre_blend("Drum & Bass", 174)
    breaks = plan_genre_blend("Breakbeat", 132)
    assert half["grid"]["snare_or_clap"] == [9]
    assert half["working_count_bpm"] == 70
    assert dnb["drum_grid_family"] == "dnb"
    assert dnb["working_count_bpm"] == 174
    assert dnb["optional_half_speed_listening_count_bpm"] == 87
    assert dnb["grid"]["snare_or_clap"] == [5, 13]
    assert dnb["grid"]["kick"] != breaks["grid"]["kick"]


def test_explicit_drum_override_and_bass_conflict():
    out = plan_genre_blend("Classic House", 128, ["Trap"], {"drums": "Trap"})
    assert out["roles"]["drums"]["profile"] == "trap"
    assert out["roles"]["bass"]["profile"] == "classic-house"
    assert out["working_count_bpm"] == 64
    assert any("Bass and drum feels differ" in w for w in out["warnings"])


def test_mood_or_format_does_not_assume_a_drum_pattern():
    no_grid = plan_genre_blend("EDM Remix", 128)
    grid = plan_genre_blend("Sadboi", 128, ["House"], {"drums": "House"})
    assert no_grid["grid"] is None
    assert no_grid["working_count_bpm"] is None
    assert grid["drum_grid_family"] == "four_floor"


@pytest.mark.parametrize("bpm", [math.nan, math.inf, 39, 241])
def test_reject_nonfinite_or_out_of_bounds_tempo(bpm):
    with pytest.raises(ValueError, match="project BPM"):
        plan_genre_blend("Tech House", bpm)


@pytest.mark.parametrize(
    "anchor,secondary,roles",
    [
        ("Breakbeats/Drum and Bass", [], {}),
        ("Bounce House/Slap House", [], {}),
        ("No such genre", [], {}),
        ("House", ["Classic House"], {}),
        ("House", ["Trance", "Trap"], {}),
        ("House", [], {"drums": "Hardstyle"}),
        ("House", [], {"vibes": "House"}),
    ],
)
def test_ambiguous_or_invalid_role_input_requires_a_clear_choice(anchor, secondary, roles):
    with pytest.raises(ValueError):
        plan_genre_blend(anchor, 128, secondary, roles)
