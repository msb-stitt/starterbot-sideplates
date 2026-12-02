# starterbot-sideplates

Side plates, standoffs and sign holders for goBILDA's FTC StarterBot with Mecanum Wheels,
`3200-2627-0004`, designed in Onshape on a simplified copy of its STEP.

![The side plates, standoffs, sign holders and hex shafts on the robot](docs/renders/assembly-iso.png)

The plan this work follows is `.docs/2026-12-01-starterbot-sideplates.md` in `ftc-claude`.

## Where the work is

- **Document:** "StarterBot side plates", owned by StudentSpires, public, id
  `c02233a3fa3f13ea38e2459e`.
- **Part Studio:** `starterbot-simplified`, element `f2ae2865e36c61c46bdf43eb`, holding the
  simplified robot and the new parts.
- **Named version:** "Upper standoffs on the top posts", `5f79580cd32fca4574a46b74`:
  https://cad.onshape.com/documents/c02233a3fa3f13ea38e2459e/v/5f79580cd32fca4574a46b74/e/f2ae2865e36c61c46bdf43eb
- **Live workspace, for editing:**
  https://cad.onshape.com/documents/c02233a3fa3f13ea38e2459e/w/2e1a5e6ee4faa8089b64cca1/e/f2ae2865e36c61c46bdf43eb
- **Files to make the parts:** the GitHub release, each plate's DXF and STEP and each printed
  part's STL and STEP.

![The battery side](docs/renders/assembly-battery-side.png)

## Making the parts

- **The plates** are 1/4 in clear polycarbonate, cut with a 1/8 in end mill. Each DXF is in
  millimetres, drawn as the plate is seen from its outer face: cut it with the outer face up.
  Layer `CUT` is the through profile and its holes. Layer `FILLET_EDGE` is the outer edge of the
  hand hold's half round, cut into the outer face only.
- **The standoffs and sign holders** are PLA, printed on a Bambu Lab X1 Carbon. Each M4 nut is
  goBILDA's nylon-insert nut. It slides into a slot in a lower or corner standoff's side, drops
  into a slot in the top of an upper standoff, or drops into a pocket in the back of a holder.
- **Each upper standoff** sits on top of a rear post, its plug down inside the post's channel,
  cleared down to about its third row of holes. Bolt it through the post's inner leg first, from
  the hopper side, then bolt the plate onto it.
- **The hex shafts** are 1/2 in hex stock cut to length and tapped 10-32 at each end.

| Battery side | Other side |
| --- | --- |
| ![The battery-side plate](docs/renders/battery-side-plate.png) | ![The other-side plate](docs/renders/other-side-plate.png) |

![A sign holder](docs/renders/sign-holder.png)

## Bill of materials

| Count | Item | Source or material |
| --- | --- | --- |
| 1 | battery-side plate, 6.35 × 416 × 379 mm | 1/4 in clear polycarbonate, CNC |
| 1 | other-side plate, 6.35 × 416 × 379 mm | 1/4 in clear polycarbonate, CNC |
| 1 | battery-side lower rail standoff, 33.85 × 40 × 24 mm | PLA, printed |
| 1 | other-side lower rail standoff, 33.85 × 40 × 24 mm | PLA, printed |
| 1 | battery-side front corner standoff, 33.85 × 32 × 13.46 mm | PLA, printed |
| 1 | other-side front corner standoff, 33.85 × 32 × 13.46 mm | PLA, printed |
| 1 | battery-side upper rail to the rear upright, 166.85 × 31.5 × 42 mm | PLA, printed |
| 1 | other-side upper rail to the rear upright, 166.85 × 31.5 × 42 mm | PLA, printed |
| 1 | battery-side sign holder, 7.5 × 212.8 × 101.4 mm | PLA, printed |
| 1 | other-side sign holder, 7.5 × 212.8 × 101.4 mm | PLA, printed |
| 2 | hex shaft, 427.69 mm long | 1/2 in hex stock, tapped 10-32 at each end, at least 1/2 in deep |
| 12 | M4 × 14 mm socket head cap screw, 8 for a lower or corner standoff to the robot's U-channel; 4 for an upper standoff's plug to its top post's inner leg | goBILDA `2800-0004-0014` |
| 20 | M4 × 18 mm socket head cap screw, 12 for a standoff to its plate; 8 for a sign holder to its plate | goBILDA `2800-0004-0018` |
| 32 | M4 washer, one under each M4 head | goBILDA `2801-0004-0008` |
| 32 | M4 nylon-insert nut, captured in the print | goBILDA `2812-0004-0007` |
| 4 | 10-32 × 5/8 in hex cap bolt, through a plate into a shaft | |

Each M4 bolt is the shortest goBILDA length that reaches two threads past its nut. Each bolt's
hole runs on through the print, so a longer bolt still fits.
`python -m starterbot_sideplates.bom` writes this table from the export.

## How the CAD is made

- **The robot:** goBILDA's STEP is not in this repository: no licence for it was found.
  `ninja robot` downloads it, checks its SHA-256, and writes a simplified copy into `build/`,
  with a report of what was removed and the meshes the drawings use. It needs the `cad`
  dependency group, OCP. `onshape_import` imports the simplified copy into the document.
- **The concept:** `src/starterbot_sideplates/concept.py` places the side plates, the printed
  standoffs and the sign holders on the robot. `ninja concept` draws them into `build/concept/`,
  over the unsimplified robot's meshes, and lists in `interference.txt` any of the robot's solids
  a new part runs into.
- **The parts:** `onshape_build` writes the battery side's features, each sketch anchored to the
  robot's own edges and faces. `onshape_rewrite` rewrites features in place by their ids, and
  names each part. The hand hold's fillet and the mirror to the other side were made in Onshape's
  GUI; the module's docstring names them. `onshape_upper` rebuilds the upper standoff on the
  top post.
- **The files:** `onshape_export` exports the parts into `build/export/`, and `onshape_render`
  renders the named version into `docs/renders/`. Both need the `onshape` dependency group and a
  signed-in agent browser. `interference` checks each exported part against the simplified
  robot's solids, and needs the `cad` group.

## Checks

`ninja check` runs ruff, ruff format, mypy and the fast tests, here and in GitHub Actions on
Linux. The tests that read the STEP are marked `slow` and run with `uv run pytest -m slow`.
