"""Write a STEP's solids as reduced triangle meshes, for drawing the concept.

    python -m starterbot_sideplates.mesh SRC.step DST.npz

Each solid's triangles, from `step.read_solids`, reduced by `fast-simplification` to at most
`MAX_TRIANGLES` a solid, with its path of instance names.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import fast_simplification
import numpy as np

from starterbot_sideplates.step import read_solids

log = logging.getLogger(__name__)

MAX_TRIANGLES = 1500


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(argv) != 2:
        log.critical("usage: python -m starterbot_sideplates.mesh SRC.step DST.npz")
        return 2
    src, dst = Path(argv[0]), Path(argv[1])
    if not src.exists():
        log.critical("no STEP file at %s", src)
        return 1
    verts, tris, offsets, names = [], [], [0], []
    base = 0
    for s in read_solids(src):
        v, t = s.vertices, s.triangles
        if len(t) > MAX_TRIANGLES:
            v, t = fast_simplification.simplify(v, t, 1 - MAX_TRIANGLES / len(t))
        verts.append(v)
        tris.append(t + base)
        base += len(v)
        offsets.append(offsets[-1] + len(t))
        names.append("/".join(s.path))
    dst.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        dst,
        vertices=np.concatenate(verts),
        triangles=np.concatenate(tris),
        offsets=np.array(offsets),
        names=np.array(names),
    )
    log.info("wrote %d solids, %d triangles to %s", len(names), offsets[-1], dst)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
