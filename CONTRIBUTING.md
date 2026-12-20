# Contributing

`main` is the only long-lived working branch. Branch from it, open a focused
PR back into `main`, verify the exact revision, and delete the short-lived
branch after merge. Use a tag for historical baselines, not a parallel
production branch. Do not rewrite shared history to make a branch list tidy.

## Test before merging

- Run `uv run pytest -q` and `git diff --check`. Run Ruff on changed Python
  files; the inherited controller has pre-existing formatting debt.
- Keep source/replacement media, project data, licenses/credentials and request
  mailboxes out of commits. Use generated fixtures or specifically cleared test
  assets. Retain dependency and adapted-code notices.
- Test the tool through MCP, not only the helper. For live FL behavior, use a
  disposable saved copy, record FL build/platform and exact target, and show
  native readback. For persistent edits reopen the actual project and compare
  the exact clip or parameter, not just the filename.
- Never overwrite an existing song or blindly repeat a mutation that timed out.
  For any output, distinguish layout verification, native decode and listening.
- Update `PRODUCTION.md` and the applicable workflow doc in the same PR.
  Describe unsupported modes and distinguish fixtures from native proof.
