"""Draw the concept sketches: the parts on the robot, and each part alone, side and 3D views.

    python -m starterbot_sideplates.draw ROBOT.npz OUT_DIR

ROBOT.npz is `mesh`'s output from the simplified STEP. The side views look along x, with the
front, -y, to the left; the 3D views look from the front, the +x side and above.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import shapely  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402
from mpl_toolkits.mplot3d.axes3d import Axes3D  # noqa: E402
from numpy.typing import NDArray  # noqa: E402
from shapely.geometry import Polygon  # noqa: E402

from starterbot_sideplates import concept as c  # noqa: E402

log = logging.getLogger(__name__)

PLATE = "#1f77b4"
PRINTED = "#2ca02c"
HOLDER = "#ff7f0e"
ROBOT_GREY = "#9a9a9a"
STEEL = "#4d4d4d"
HAND_ROOM = 40.0  # mm behind a hand hole's plate a hand needs clear

Box3 = tuple[tuple[float, float], tuple[float, float], tuple[float, float]]


def load_robot(path: Path) -> tuple[NDArray[np.float64], list[str], NDArray[np.int64]]:
    """The robot's triangles as an (n, 3, 3) array, each solid's name, and each triangle's solid."""
    d = np.load(path)
    v, t, off = d["vertices"], d["triangles"], d["offsets"]
    owner = np.repeat(np.arange(len(off) - 1), np.diff(off))
    return v[t], [str(n) for n in d["names"]], owner


# --- 3D pieces -------------------------------------------------------------------------------


def box_faces(b: Box3) -> list[NDArray[np.float64]]:
    (x0, x1), (y0, y1), (z0, z1) = b
    p = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)])
    quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
    return [p[list(q)] for q in quads]


def slab_faces(shape: shapely.Geometry, x0: float, x1: float) -> list[NDArray[np.float64]]:
    """A plate's outline in (y, z), extruded along x from x0 to x1, as triangles and wall quads."""
    faces: list[NDArray[np.float64]] = []
    for tri in shapely.constrained_delaunay_triangles(shape).geoms:
        yz = np.array(tri.exterior.coords)[:3]
        for x in (x0, x1):
            faces.append(np.column_stack([np.full(3, x), yz]))
    for poly in c.as_polygons(shape):
        for ring in [poly.exterior, *poly.interiors]:
            q = np.array(ring.coords)
            for (ya, za), (yb, zb) in zip(q[:-1], q[1:], strict=True):
                faces.append(np.array([[x0, ya, za], [x0, yb, zb], [x1, yb, zb], [x1, ya, za]]))
    return faces


def hexagon(y: float, z: float) -> NDArray[np.float64]:
    """A 1/2 in hex's corners in (y, z), its flats top and bottom."""
    r = c.HEX / 2 / np.cos(np.pi / 6)
    a = np.arange(6) * np.pi / 3
    return np.column_stack([y + r * np.cos(a), z + r * np.sin(a)])


def shaft_faces(s: c.Shaft) -> list[NDArray[np.float64]]:
    """A shaft from one plate's inner face to the other's, as its hex prism."""
    xi = c.plate_inner_x()
    h = hexagon(s.y, s.z)
    faces = [np.column_stack([np.full(6, x), h]) for x in (-xi, xi)]
    for k in range(6):
        (ya, za), (yb, zb) = h[k], h[(k + 1) % 6]
        faces.append(np.array([[-xi, ya, za], [-xi, yb, zb], [xi, yb, zb], [xi, ya, za]]))
    return faces


def all_shaft_faces() -> list[NDArray[np.float64]]:
    return [f for s in c.shafts() for f in shaft_faces(s)]


def mirror(faces: Iterable[NDArray[np.float64]]) -> list[NDArray[np.float64]]:
    return [f * np.array([-1.0, 1.0, 1.0]) for f in faces]


def holder_faces(b: Box3, side: int) -> list[NDArray[np.float64]]:
    """The holder as its box, with the sign's red face showing through its window."""
    (x0, x1), (y0, y1), (z0, z1) = b
    faces = box_faces(b)
    xo = x1 if side > 0 else x0
    w, base, top = c.window_inset(), c.HOLDER_BASE, c.HOLDER_BASE + c.WINDOW[1]
    win = np.array(
        [
            [xo, y0 + w, z0 + base],
            [xo, y1 - w, z0 + base],
            [xo, y1 - w, z0 + top],
            [xo, y0 + w, z0 + top],
        ]
    )
    return faces + [win + np.array([0.2 * side, 0.0, 0.0])]


def window_patch(y0: float, y1: float, z0: float) -> Rectangle:
    """The sign's red face through the window of a holder from y0 to y1, its bottom at z0."""
    w = c.window_inset()
    return Rectangle(
        (y0 + w, z0 + c.HOLDER_BASE), y1 - y0 - 2 * w, c.WINDOW[1], color="#d62728", alpha=0.7
    )


def nut(y: float, z: float) -> NDArray[np.float64]:
    """An M4 nut's hexagon in (y, z), its flats `M4_NUT_FLATS` apart."""
    r = c.M4_NUT_FLATS / 2 / np.cos(np.pi / 6)
    a = np.pi / 6 + np.arange(6) * np.pi / 3
    return np.stack([y + r * np.cos(a), z + r * np.sin(a)], axis=1)


def side_parts(side: int) -> list[tuple[list[NDArray[np.float64]], str, float]]:
    """The new parts on one side, as (faces, colour, alpha)."""
    xi, xo = c.plate_inner_x(), c.plate_outer_x()
    plate = slab_faces(c.plate(side), xi, xo)
    holder = holder_faces(c.holder_box(), 1)
    blocks = [f for b in c.blocks() for f in box_faces((b.x, b.y, b.z))]
    parts = [
        (plate, PLATE, 0.25),
        (holder[:-1], HOLDER, 0.9),
        (holder[-1:], "#d62728", 1.0),
        (blocks, PRINTED, 0.95),
    ]
    if side < 0:
        parts = [(mirror(f), col, a) for f, col, a in parts]
    return parts


def draw_3d(
    ax: Axes3D,
    tris: NDArray[np.float64] | None,
    parts: list[tuple[list[NDArray[np.float64]], str, float]],
) -> None:
    if tris is not None:
        ax.add_collection3d(
            Poly3DCollection(tris, facecolor=ROBOT_GREY, edgecolor="none", alpha=0.35, linewidth=0)
        )
    pts = [np.concatenate(f) for f, _, _ in parts if f]
    for faces, colour, alpha in parts:
        tri = [f for f in faces if len(f) == 3]
        quad = [f for f in faces if len(f) != 3]
        if tri:
            ax.add_collection3d(
                Poly3DCollection(tri, facecolor=colour, edgecolor="none", linewidth=0, alpha=alpha)
            )
        if quad:
            ax.add_collection3d(
                Poly3DCollection(
                    quad, facecolor=colour, edgecolor="#333333", linewidth=0.2, alpha=alpha
                )
            )
    allp = np.concatenate(pts + ([tris.reshape(-1, 3)] if tris is not None else []))
    lo, hi = allp.min(0), allp.max(0)
    mid, half = (lo + hi) / 2, (hi - lo).max() / 2
    ax.set_xlim(mid[0] - half, mid[0] + half)
    ax.set_ylim(mid[1] - half, mid[1] + half)
    ax.set_zlim(mid[2] - half, mid[2] + half)
    ax.set_box_aspect((1, 1, 1))
    ax.view_init(elev=22, azim=-35)
    ax.set_xlabel("x (mm)")
    ax.set_ylabel("y (mm)")
    ax.set_zlabel("z (mm)")


# --- side views ------------------------------------------------------------------------------


def draw_outline(
    ax: Axes, shape: shapely.Geometry, colour: str, lw: float = 1.4, ls: str = "-"
) -> None:
    for poly in c.as_polygons(shape):
        for ring in [poly.exterior, *poly.interiors]:
            q = np.array(ring.coords)
            ax.plot(q[:, 0], q[:, 1], color=colour, lw=lw, ls=ls)


def draw_side(
    ax: Axes, side: int, tris: NDArray[np.float64] | None, title: str, with_parts: bool = True
) -> None:
    if tris is not None:
        near = tris[(tris[:, :, 0].mean(1) * side) > 0]
        far = tris[(tris[:, :, 0].mean(1) * side) <= 0]
        ax.add_collection(
            PolyCollection(list(far[:, :, 1:]), facecolor="#dddddd", edgecolor="none")
        )
        ax.add_collection(
            PolyCollection(list(near[:, :, 1:]), facecolor="#b0b0b0", edgecolor="none")
        )
    ax.fill(*np.array(c.plate(side).exterior.coords).T, color=PLATE, alpha=0.12)
    draw_outline(ax, c.plate(side), PLATE)
    draw_fillet_edge(ax)
    for s in c.shafts():
        ax.fill(*hexagon(s.y, s.z).T, color=STEEL, alpha=0.8)
    if with_parts:
        _, (y0, y1), (z0, z1) = c.holder_box()
        ax.add_patch(plt.Rectangle((y0, z0), y1 - y0, z1 - z0, fill=False, ec=HOLDER, lw=1.4))
        ax.add_patch(window_patch(y0, y1, z0))
        ax.text(
            (y0 + y1) / 2,
            z0 + 52,
            "31459",
            color="white",
            ha="center",
            va="center",
            fontsize=13,
            fontweight="bold",
        )
        for b in c.blocks():
            ax.add_patch(
                plt.Rectangle(
                    (b.y[0], b.z[0]),
                    b.y[1] - b.y[0],
                    b.z[1] - b.z[0],
                    fill=False,
                    ec=PRINTED,
                    lw=1.4,
                    ls="--",
                )
            )
            for y, z in b.bolts_robot:
                ax.plot(y, z, "o", ms=3, color=PRINTED)
    floor, top = c.ROBOT.floor_z, c.ROBOT.floor_z + c.MAX_HEIGHT
    ax.axhline(floor, color="black", lw=0.8)
    ax.axhline(top, color="#d62728", lw=0.8, ls=":")
    ax.text(c.ROBOT.front_y, top + 4, "17.5 in above the floor", color="#d62728", fontsize=7)
    for y in (c.ROBOT.front_y, c.ROBOT.rear_y):
        ax.axvline(y, color="black", lw=0.6, ls=":")
    ax.set_aspect("equal")
    ax.set_xlim(c.ROBOT.front_y - 20, c.ROBOT.rear_y + 20)
    ax.set_ylim(floor - 15, top + 20)
    ax.set_xlabel("y (mm), front at left" if side > 0 else "y (mm), front at left, seen from -x")
    ax.set_ylabel("z (mm)")
    ax.set_title(title, fontsize=10)


def draw_fillet_edge(ax: Axes) -> None:
    """Where the hand hold's fillet meets the plate's outer face, dashed."""
    for hole in c.hand_holes():
        draw_outline(ax, hole.buffer(c.HAND_HOLE_FILLET, quad_segs=16), PLATE, lw=0.8, ls="--")


def part_side(ax: Axes, shape: Polygon | shapely.Geometry, title: str) -> None:
    draw_outline(ax, shape, PLATE)
    draw_fillet_edge(ax)
    ax.set_aspect("equal")
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("y (mm)")
    ax.set_ylabel("z (mm)")


def interference(
    tris: NDArray[np.float64], names: list[str], owner: NDArray[np.int64]
) -> list[str]:
    """For each new part, the robot's solids with a vertex inside it, 0.5 mm in from its faces;
    and for each hand hole, those within `HAND_ROOM` behind it."""
    pts = tris.reshape(-1, 3)
    who = np.repeat(owner, 3)
    xi, xo = c.plate_inner_x(), c.plate_outer_x()
    lines = []
    for side in (1, -1):
        boxes: list[tuple[str, Box3]] = [("sign holder", c.holder_box())]
        boxes += [(b.name, (b.x, b.y, b.z)) for b in c.blocks()]
        for name, (bx, by, bz) in boxes:
            if side < 0:
                bx = c.mirror_x(bx)
            inside = np.ones(len(pts), bool)
            for k, (lo, hi) in enumerate((bx, by, bz)):
                inside &= (pts[:, k] > lo + 0.5) & (pts[:, k] < hi - 0.5)
            hit = sorted({names[i].split("/")[1] for i in np.unique(who[inside])})
            lines.append(f"side {side:+d} {name}: {', '.join(hit) if hit else 'clear'}")
        if side > 0:
            r = c.HEX / 2 / np.cos(np.pi / 6)
            for s in c.shafts():
                on = (np.abs(pts[:, 0]) < xi - 0.5) & (
                    np.hypot(pts[:, 1] - s.y, pts[:, 2] - s.z) < r - 0.5
                )
                hit = sorted({names[i].split("/")[1] for i in np.unique(who[on])})
                lines.append(f"{s.name}: {', '.join(hit) if hit else 'clear'}")
        x0, x1 = (xi, xo) if side > 0 else c.mirror_x((xi, xo))
        near = (pts[:, 0] > x0 + 0.5) & (pts[:, 0] < x1 - 0.5)
        idx = np.flatnonzero(near)
        plate = c.plate(side).buffer(-0.5)
        hit_set = {
            names[who[i]].split("/")[1]
            for i in idx
            if plate.contains(shapely.Point(pts[i, 1], pts[i, 2]))
        }
        lines.append(f"side {side:+d} plate: {', '.join(sorted(hit_set)) if hit_set else 'clear'}")
        for k, hole in enumerate(c.hand_holes(), 1):
            y0, z0, y1, z1 = hole.bounds
            behind = (
                (pts[:, 0] * side > xi - HAND_ROOM)
                & (pts[:, 0] * side < xi)
                & (pts[:, 1] > y0)
                & (pts[:, 1] < y1)
                & (pts[:, 2] > z0)
                & (pts[:, 2] < z1)
            )
            hit = sorted({names[i].split("/")[1] for i in np.unique(who[behind])})
            room = ", ".join(hit) if hit else "clear"
            lines.append(f"side {side:+d} hand hole {k}, {HAND_ROOM:.0f} mm behind: {room}")
    return lines


def ax3(fig: plt.Figure, rows: int, cols: int, index: int) -> Axes3D:
    ax = fig.add_subplot(rows, cols, index, projection="3d")
    assert isinstance(ax, Axes3D)
    return ax


def save(fig: plt.Figure, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    log.info("wrote %s", path)


def draw_along(ax: Axes, tris: NDArray[np.float64], a: int, b: int, title: str) -> None:
    """The assembly projected onto axes `a` and `b` of (x, y, z): the robot grey, each new part as
    its outline. Front view: a = 0, b = 2; top view: a = 0, b = 1."""
    ax.add_collection(
        PolyCollection(list(tris[:, :, [a, b]]), facecolor="#b0b0b0", edgecolor="none", alpha=0.5)
    )
    xi, xo = c.plate_inner_x(), c.plate_outer_x()
    y0, z0, y1, z1 = c.plate(1).bounds
    for side in (1, -1):
        px = (xi, xo) if side > 0 else c.mirror_x((xi, xo))
        boxes: list[tuple[Box3, str, str, float]] = [((px, (y0, y1), (z0, z1)), PLATE, "-", 0.3)]
        hx, hy, hz = c.holder_box()
        boxes.append(((hx if side > 0 else c.mirror_x(hx), hy, hz), HOLDER, "-", 0.5))
        for blk in c.blocks():
            bx = blk.x if side > 0 else c.mirror_x(blk.x)
            boxes.append(((bx, blk.y, blk.z), PRINTED, "--", 0.5))
        if side > 0:
            r = c.HEX / 2 / np.cos(np.pi / 6)
            for s in c.shafts():
                box3 = ((-xi, xi), (s.y - r, s.y + r), (s.z - c.HEX / 2, s.z + c.HEX / 2))
                boxes.append((box3, STEEL, "-", 0.8))
        for box3, colour, ls, alpha in boxes:
            (u0, u1), (v0, v1) = box3[a], box3[b]
            ax.add_patch(
                plt.Rectangle((u0, v0), u1 - u0, v1 - v0, fc=colour, ec=colour, alpha=alpha, ls=ls)
            )
    r = c.ROBOT
    ax.axvline(-r.wheel_outer_x, color="black", lw=0.6, ls=":")
    ax.axvline(r.wheel_outer_x, color="black", lw=0.6, ls=":")
    if b == 2:
        top = r.floor_z + c.MAX_HEIGHT
        ax.axhline(r.floor_z, color="black", lw=0.8)
        ax.axhline(top, color="#d62728", lw=0.8, ls=":")
        ax.text(-r.wheel_outer_x, top + 4, "17.5 in above the floor", color="#d62728", fontsize=7)
        ax.set_ylim(r.floor_z - 15, top + 20)
        ax.set_ylabel("z (mm)")
    else:
        for y in (r.front_y, r.rear_y):
            ax.axhline(y, color="black", lw=0.6, ls=":")
        ax.set_ylim(r.front_y - 20, r.rear_y + 20)
        ax.set_ylabel("y (mm), front at the bottom")
    ax.set_xlim(-r.wheel_outer_x - 20, r.wheel_outer_x + 20)
    ax.set_aspect("equal")
    ax.set_xlabel("x (mm), the battery side at right")
    ax.set_title(title, fontsize=10)


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(argv) != 2:
        log.critical("usage: python -m starterbot_sideplates.draw ROBOT.npz OUT_DIR")
        return 2
    robot, out = Path(argv[0]), Path(argv[1])
    if not robot.exists():
        log.critical("no robot meshes at %s", robot)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    tris, names, owner = load_robot(robot)
    report = interference(tris, names, owner)
    (out / "interference.txt").write_text("\n".join(report) + "\n")
    for line in report:
        log.info("%s", line)

    fig = plt.figure(figsize=(16, 11))
    draw_side(fig.add_subplot(2, 2, 1), 1, tris, "Assembled, seen from +x: the battery side")
    draw_side(fig.add_subplot(2, 2, 2), -1, tris, "Assembled, seen from -x, drawn front at left")
    ax = ax3(fig, 2, 1, 2)
    draw_3d(ax, tris, side_parts(1) + side_parts(-1) + [(all_shaft_faces(), STEEL, 1.0)])
    ax.set_title("Assembled, 3D", fontsize=10)
    save(fig, out / "assembly.png")

    fig = plt.figure(figsize=(16, 8))
    draw_along(fig.add_subplot(1, 2, 1), tris, 0, 2, "Assembled, front view, from -y")
    draw_along(fig.add_subplot(1, 2, 2), tris, 0, 1, "Assembled, top view, from +z")
    save(fig, out / "assembly-front-top.png")

    xi, xo = c.plate_inner_x(), c.plate_outer_x()
    for side, name in ((1, "plate-battery-side"), (-1, "plate-other-side")):
        fig = plt.figure(figsize=(14, 5.5))
        part_side(fig.add_subplot(1, 2, 1), c.plate(side), f"{name}: side view, front at left")
        ax = ax3(fig, 1, 2, 2)
        faces = slab_faces(c.plate(side), xi, xo)
        draw_3d(ax, None, [(faces if side > 0 else mirror(faces), PLATE, 0.6)])
        ax.set_title(f"{name}: 3D", fontsize=10)
        save(fig, out / f"{name}.png")

    (hx, hy, hz) = c.holder_box()
    fig = plt.figure(figsize=(12, 5))
    ax2 = fig.add_subplot(1, 2, 1)
    ax2.add_patch(
        plt.Rectangle((hy[0], hz[0]), hy[1] - hy[0], hz[1] - hz[0], fill=False, ec=HOLDER, lw=1.4)
    )
    ax2.add_patch(window_patch(hy[0], hy[1], hz[0]))
    for y in (hy[0] + c.HOLDER_END, hy[1] - c.HOLDER_END):
        ax2.plot([y, y], [hz[0] + c.HOLDER_BASE, hz[1]], color=HOLDER, lw=0.8, ls="--")
    for y, z in c.holder_bolts():
        ax2.add_patch(plt.Circle((y, z), c.M4_HOLE / 2, fill=False, ec="black", lw=0.8))
        ax2.fill(*nut(y, z).T, fill=False, ec=PRINTED, lw=0.8)
    ax2.set_aspect("equal")
    ax2.autoscale()
    ax2.set_title("sign holder: side view; the slot's ends dashed, its bolts and nuts", fontsize=10)
    ax2.set_xlabel("y (mm)")
    ax2.set_ylabel("z (mm)")
    ax = ax3(fig, 1, 2, 2)
    hf = holder_faces((hx, hy, hz), 1)
    draw_3d(ax, None, [(hf[:-1], HOLDER, 0.9), (hf[-1:], "#d62728", 1.0)])
    ax.set_title("sign holder: 3D", fontsize=10)
    save(fig, out / "sign-holder.png")

    for b in c.blocks():
        fig = plt.figure(figsize=(12, 5))
        ax2 = fig.add_subplot(1, 2, 1)
        ax2.add_patch(
            plt.Rectangle(
                (b.y[0], b.z[0]), b.y[1] - b.y[0], b.z[1] - b.z[0], fill=False, ec=PRINTED, lw=1.4
            )
        )
        for y, z in b.bolts_robot:
            ax2.plot(y, z, "o", ms=5, color=PRINTED)
        ax2.set_aspect("equal")
        ax2.autoscale()
        ax2.margins(0.3)
        ax2.set_title(f"{b.name}: side view, the robot's holes it bolts to", fontsize=10)
        ax2.set_xlabel("y (mm)")
        ax2.set_ylabel("z (mm)")
        ax = ax3(fig, 1, 2, 2)
        draw_3d(ax, None, [(box_faces((b.x, b.y, b.z)), PRINTED, 0.9)])
        ax.set_title(f"{b.name}: 3D, {b.x[1] - b.x[0]:.1f} mm long", fontsize=10)
        save(fig, out / f"{b.name.replace(' ', '-')}.png")

    for sh in c.shafts():
        fig = plt.figure(figsize=(12, 5))
        ax2 = fig.add_subplot(1, 2, 1)
        ax2.fill(*hexagon(sh.y, sh.z).T, color=STEEL, alpha=0.8)
        ax2.add_patch(plt.Circle((sh.y, sh.z), 0.159 * c.INCH / 2, color="white"))
        ax2.set_aspect("equal")
        ax2.autoscale()
        ax2.margins(0.5)
        ax2.set_title(f"{sh.name}: end view, 1/2 in hex, tapped 10-32", fontsize=10)
        ax2.set_xlabel("y (mm)")
        ax2.set_ylabel("z (mm)")
        ax = ax3(fig, 1, 2, 2)
        draw_3d(ax, None, [(shaft_faces(sh), STEEL, 0.9)])
        ax.set_title(f"{sh.name}: 3D, {2 * c.plate_inner_x():.1f} mm long", fontsize=10)
        save(fig, out / f"{sh.name.replace(' ', '-')}.png")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
