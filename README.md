# starterbot-sideplates

Side plates, standoffs and sign holders for goBILDA's FTC StarterBot with Mecanum Wheels,
`3200-2627-0004`, designed in Onshape on a simplified copy of its STEP.

The plan this work follows is `.docs/2026-12-01-starterbot-sideplates.md` in `ftc-claude`.

## The robot's CAD

goBILDA's STEP is not in this repository: no licence for it was found. `ninja robot` downloads
it, checks its SHA-256, and writes a simplified copy into `build/`.

## Checks

`ninja check` runs ruff, ruff format, mypy and the fast tests, here and in GitHub Actions on
Linux. The tests that read the STEP are marked `slow` and run with `uv run pytest -m slow`.
