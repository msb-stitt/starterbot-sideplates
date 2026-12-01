"""Draw the robot unsimplified and simplified, beside each other, from four views.

    python -m starterbot_sideplates.compare FULL.npz SIMPLIFIED.npz OUT.png

Each .npz is `mesh`'s output. The views are the front, looking along +y; the +x side; the top;
and a 3D view.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

from starterbot_sideplates.draw import ax3, load_robot, save  # noqa: E402

log = logging.getLogger(__name__)

VIEWS = (("front, from -y", (0, 2)), ("side, from +x", (1, 2)), ("top", (0, 1)))


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(argv) != 3:
        log.critical("usage: python -m starterbot_sideplates.compare FULL.npz SIMPLIFIED.npz OUT")
        return 2
    full, simple, out = (Path(a) for a in argv)
    for p in (full, simple):
        if not p.exists():
            log.critical("no robot meshes at %s", p)
            return 1
    fig = plt.figure(figsize=(20, 10))
    for row, (path, label) in enumerate(((full, "unsimplified"), (simple, "simplified"))):
        tris, names, _ = load_robot(path)
        for col, (view, (a, b)) in enumerate(VIEWS):
            ax = fig.add_subplot(2, 4, 4 * row + col + 1)
            ax.add_collection(
                PolyCollection(
                    list(tris[:, :, [a, b]]), facecolor="#808080", edgecolor="none", alpha=0.25
                )
            )
            ax.autoscale()
            ax.set_aspect("equal")
            ax.set_title(f"{label}: {view}", fontsize=9)
        ax = ax3(fig, 2, 4, 4 * row + 4)
        ax.add_collection3d(
            Poly3DCollection(tris, facecolor="#808080", edgecolor="none", alpha=0.3)
        )
        pts = tris.reshape(-1, 3)
        lo, hi = pts.min(0), pts.max(0)
        mid, half = (lo + hi) / 2, (hi - lo).max() / 2
        ax.set_xlim(mid[0] - half, mid[0] + half)
        ax.set_ylim(mid[1] - half, mid[1] + half)
        ax.set_zlim(mid[2] - half, mid[2] + half)
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=22, azim=-35)
        ax.set_title(f"{label}: {len(names)} solids, {len(tris)} triangles", fontsize=9)
        log.info("%s: %d solids, box %s to %s", label, len(names), lo.round(1), hi.round(1))
    save(fig, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
