# starterbot-sideplates

Side plates, standoffs and sign holders for goBILDA's FTC StarterBot with Mecanum Wheels,
`3200-2627-0004`, designed in Onshape on a simplified copy of its STEP.

The plan this work follows is `.docs/2026-12-01-starterbot-sideplates.md` in `ftc-claude`.

## The robot's CAD

goBILDA's STEP is not in this repository: no licence for it was found. `ninja robot` downloads
it, checks its SHA-256, and writes a simplified copy into `build/`, with a report of what was
removed and the meshes the drawings use. It needs the `cad` dependency group, OCP.

## The concept

`src/starterbot_sideplates/concept.py` places the side plates, the printed standoffs and the sign
holders on the robot. `ninja concept` draws them into `build/concept/`, over the unsimplified
robot's meshes: the assembly from the sides, the front, the top and in 3D, and each part alone.
It lists in `interference.txt` any of the robot's solids a new part runs into.

## Checks

`ninja check` runs ruff, ruff format, mypy and the fast tests, here and in GitHub Actions on
Linux. The tests that read the STEP are marked `slow` and run with `uv run pytest -m slow`.
