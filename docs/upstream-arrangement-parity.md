# Upstream control parity

This integration preserves the ancestry of upstream `ea97844` (PRs #17, #19,
and #20). Pattern and Playlist metadata controls do not place clips or edit
notes. Both ends of the local bridge must be updated before using the new tools.

- `fl_get_transport_status` includes current tempo in BPM (including fractions)
  along with playback, recording, position and loop mode. An older controller
  that doesn't return tempo is not reported as 0 BPM.
- `fl_get_patterns` reads names and colors of populated patterns, including
  noncontiguous IDs. `fl_get_playlist_tracks` lists custom-named lanes.
- `fl_set_pattern` and `fl_set_playlist_track` preview by default. Check the
  current project, index, name and color, then call again with
  `dry_run=false` if the change is wanted. They refuse invalid input,
  unsafe edit state, playback or recording. Writes report the live readback,
  and a partial error or mismatched readback is not permission to retry blindly.
  They do not create patterns or save the project.
- Plugin readings use the actual plugin name rather than a channel label and
  use the documented global index argument for background color. Our prior
  channel-volume/pan pickup and normalized-volume argument correction remains
  intact. See the [Image-Line scripting API](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/midi_scripting.htm).

Tests exercise controller and MCP calls with mocked FL APIs, argument slots,
sparse pattern IDs, and preview or failed-write behavior. Native FL UI color
and parameter verification was not part of these tests.

Native macOS FL Studio 26.1.7 smoke: transport reported 168 BPM, four named
Playlist tracks and one pattern were returned, and a Playlist metadata preview
reported current/desired values without writing. Unit tests cover writes and
readback; this app smoke used the preview only.
