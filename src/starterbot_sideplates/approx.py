"""Rough stand-ins for parts too detailed to keep: a wheel as a stack of tubes, a block as columns.

A wheel's stand-in is the shape it sweeps as it turns, cut along its axis into slices, each slice
a tube from the least to the greatest distance of the wheel's mesh from the axis; slices whose
radii differ by less than `MERGE_MM` join, so the stack has few steps. Its mounting holes, as
`mounting` picks them, are cut through it as plain holes.

A block's stand-in is a grid of `CELL_MM` columns along its thinnest direction, each running from
the lowest to the highest point of its mesh in that column, rounded outward to `QUANTUM_MM`;
columns that match are joined into rectangles, as `rects` does, so the block is few boxes. It is
larger than the part, by up to a cell beside it and the part's hollows filled, and the parts
around it are cut from it so it does not run into them.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

from starterbot_sideplates.revolve import ON_AXIS_MM
from starterbot_sideplates.threads import axis_key

MERGE_MM = 1.0
MARGIN_MM = 0.2  # a tube is this much wider outside and narrower inside than the mesh
CELL_MM = 2.0
QUANTUM_MM = 0.5
# goBILDA's hub patterns: the bore on the axis, and holes on 16 mm and 32 mm squares.
MOUNT_RADII_MM = (0.0, 8.0 * math.sqrt(2.0), 16.0 * math.sqrt(2.0))
MOUNT_TOL_MM = 0.3
MOUNT_MIN_DIA_MM = 3.0  # a smaller cylinder face is a fillet, not a hole

Step = tuple[float, float, float, float]  # t0, t1, inner radius, outer radius


def steps(
    points: NDArray[np.float64],
    origin: NDArray[np.float64],
    axis: NDArray[np.float64],
    bins: int,
    merge: float = MERGE_MM,
    margin: float = MARGIN_MM,
) -> list[Step]:
    """The tubes holding `points` about `axis`: each a run of slices along it whose radii
    differ by less than `merge`, from the least inner to the greatest outer radius of the run."""
    d = axis / np.linalg.norm(axis)
    w = points - origin
    t = w @ d
    rho = np.linalg.norm(w - t[:, None] * d, axis=1)
    edges = np.linspace(t.min(), t.max(), bins + 1)
    k = np.clip(np.searchsorted(edges, t, side="right") - 1, 0, bins - 1)
    r_out = np.full(bins, -np.inf)
    r_in = np.full(bins, np.inf)
    np.maximum.at(r_out, k, rho)
    np.minimum.at(r_in, k, rho)
    out: list[Step] = []
    for s in range(bins):
        if not np.isfinite(r_out[s]):
            continue
        lo = max(0.0, float(r_in[s]) - margin)
        lo = 0.0 if lo < ON_AXIS_MM else lo
        hi = float(r_out[s]) + margin
        t0, t1 = float(edges[s]), float(edges[s + 1])
        if out:
            p0, p1, plo, phi = out[-1]
            if abs(p1 - t0) < 1e-9 and abs(phi - hi) < merge and abs(plo - lo) < merge:
                out[-1] = (p0, t1, min(plo, lo), max(phi, hi))
                continue
        out.append((t0, t1, lo, hi))
    return out


def stepped_ring(tubes: list[Step]) -> list[tuple[float, float]]:
    """The closed outline, as (t, r), whose revolution about the axis is the stack of `tubes`:
    along their outsides from the first to the last, then back along their insides."""
    ring: list[tuple[float, float]] = [(tubes[0][0], tubes[0][2])]
    for t0, t1, _, hi in tubes:
        ring += [(t0, hi), (t1, hi)]
    for t0, t1, lo, _ in reversed(tubes):
        ring += [(t1, lo), (t0, lo)]
    out: list[tuple[float, float]] = []
    for q in ring:
        if not out or math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) > 1e-6:
            out.append(q)
    if math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-6:
        out.pop()
    return out


def mounting(
    holes: list[tuple[NDArray[np.float64], NDArray[np.float64], float]],
    origin: NDArray[np.float64],
    axis: NDArray[np.float64],
) -> list[tuple[NDArray[np.float64], float]]:
    """Of the holes (a point on its axis, its direction, its radius), those a wheel mounts by:
    parallel to `axis`, at least `MOUNT_MIN_DIA_MM` across, and on the axis or on one of goBILDA's
    patterns, `MOUNT_RADII_MM`. Each as the point where its axis is nearest `origin`, and its
    radius."""
    d = axis / np.linalg.norm(axis)
    out = []
    for p, a, r in holes:
        if abs(float(a @ d)) / float(np.linalg.norm(a)) < 0.999 or 2 * r < MOUNT_MIN_DIA_MM:
            continue
        w = p - origin
        foot = origin + w - (w @ d) * d
        rad = float(np.linalg.norm(foot - origin))
        if any(abs(rad - m) <= MOUNT_TOL_MM for m in MOUNT_RADII_MM):
            out.append((foot, r))
    return out


Field = dict[tuple[int, int], tuple[float, float]]


def heightfield(
    points: NDArray[np.float64], cell: float = CELL_MM, quantum: float = QUANTUM_MM
) -> Field:
    """For each `cell` square of x and y holding a point, the lowest and highest z of its points,
    rounded outward to `quantum`; cell (i, j) spans x from i * cell and y from j * cell."""
    ij = np.floor(points[:, :2] / cell).astype(int)
    out: Field = {}
    order = np.lexsort((ij[:, 1], ij[:, 0]))
    ij, z = ij[order], points[order, 2]
    keys, start = np.unique(ij, axis=0, return_index=True)
    bounds = [*start[1:], len(z)]
    for (i, j), s, e in zip(keys, start, bounds, strict=True):
        lo = math.floor(float(z[s:e].min()) / quantum) * quantum
        hi = math.ceil(float(z[s:e].max()) / quantum) * quantum
        out[(int(i), int(j))] = (lo, hi)
    return out


Rect = tuple[int, int, int, int, float, float]  # i0, i1, j0, j1 (ends excluded), z low, z high


def rects(field: Field) -> list[Rect]:
    """The cells of `field` joined into rectangles of equal height: runs along j in each row,
    then a run joined to the same run in the next row."""
    rows: dict[int, list[tuple[int, int, float, float]]] = {}
    for i in sorted({i for i, _ in field}):
        js = sorted(j for ii, j in field if ii == i)
        runs: list[tuple[int, int, float, float]] = []
        for j in js:
            z = field[(i, j)]
            if runs and runs[-1][1] == j and runs[-1][2:] == z:
                runs[-1] = (runs[-1][0], j + 1, *z)
            else:
                runs.append((j, j + 1, *z))
        rows[i] = runs
    out: list[Rect] = []
    open_: dict[tuple[int, int, float, float], int] = {}
    last = None
    for i in sorted(rows):
        here = set(rows[i])
        for run, i0 in list(open_.items()):
            if run not in here or last != i - 1:
                out.append((i0, last + 1 if last is not None else i0 + 1, *run))
                del open_[run]
        for run in rows[i]:
            open_.setdefault(run, i)
        last = i
    for run, i0 in open_.items():
        out.append((i0, (last if last is not None else i0) + 1, *run))
    return out


Cutter = tuple[NDArray[np.float64], NDArray[np.float64], float, float]  # base, axis, r, length


def one_per_axis(cutters: list[Cutter], extend: float) -> list[Cutter]:
    """The cutters sharing an axis joined into one, at the narrowest's radius, running over them
    all and `extend` beyond each end; cutters that overlap end to end fail a boolean cut."""
    groups: dict[tuple[float, ...], list[Cutter]] = {}
    for c in cutters:
        groups.setdefault(axis_key(c[0], c[1]), []).append(c)
    out: list[Cutter] = []
    for group in groups.values():
        d = group[0][1] / np.linalg.norm(group[0][1])
        spans = []
        for base, a, _, length in group:
            t = float(base @ d)
            spans += [t, t + length] if float(a @ d) > 0 else [t, t - length]
        p0 = group[0][0] - float(group[0][0] @ d) * d
        t0, t1 = min(spans) - extend, max(spans) + extend
        out.append((p0 + t0 * d, d, min(c[2] for c in group), t1 - t0))
    return out


CLEAR_MM = 0.25  # a hole's wall is kept this far from the grid its columns' faces lie on
WIDEN_MM = 0.5  # a hole is widened by up to this to keep it so
WIDEN_STEP_MM = 0.01


def off_grid_radius(
    centre: NDArray[np.float64], axis: NDArray[np.float64], r: float, grid: NDArray[np.float64]
) -> float:
    """The radius, from `r` to `r + WIDEN_MM`, keeping a hole's walls furthest from the planes its
    block's faces lie on, `grid[m]` apart along each axis m across the hole, stopping at the first
    that keeps them `CLEAR_MM` away; a wall nearly on a face's plane leaves a sliver a boolean cut
    makes and Onshape refuses. `r` for a hole not along one of the axes."""
    d = np.abs(axis) / np.linalg.norm(axis)
    if d.max() < 0.999:
        return r
    across = [m for m in range(3) if d[m] < 0.5]
    best, best_r = -1.0, r
    for k in range(int(round(WIDEN_MM / WIDEN_STEP_MM)) + 1):
        rr = r + k * WIDEN_STEP_MM
        gap = min(
            min(
                abs(w / grid[m] - round(w / grid[m])) * grid[m]
                for w in (centre[m] - rr, centre[m] + rr)
            )
            for m in across
        )
        if gap > best + 1e-9:
            best, best_r = gap, rr
        if gap >= CLEAR_MM - 1e-9:
            return rr
    return best_r


LEVEL_MERGE_MM = 0.05  # planar faces' heights closer than this are one level
ROUNDISH_MM = 2.0  # an inner outline whose radius varies less than this is a hole, made round


def levels(heights: list[float], merge: float = LEVEL_MERGE_MM) -> list[float]:
    """The distinct heights of a part's flat faces across its thinnest direction, the boundaries
    of its layers, lowest first."""
    out: list[float] = []
    for h in sorted(heights):
        if not out or h - out[-1] > merge:
            out.append(h)
    return out


def section_heights(z0: float, z1: float, skips: list[tuple[float, float]]) -> list[float]:
    """Where to take the outline of the layer from `z0` to `z1`, best first: its middle, then the
    heights in it furthest from each span in `skips`, the cross holes, so their walls stay whole.
    A section can come back empty at a height, so more than one is given."""
    tries = [(z0 + z1) / 2, *np.linspace(z0, z1, 41)[1:-1]]

    def clear(h: float) -> float:
        return min(
            (-1.0 if a < h < b else min(abs(h - a), abs(h - b)) for a, b in skips), default=1.0
        )

    mid, rest = tries[0], sorted(tries[1:], key=clear, reverse=True)
    return [h for h in ([mid] if clear(mid) >= 0.0 else []) + rest if clear(h) >= 0.0]


def roundish(points: NDArray[np.float64]) -> tuple[NDArray[np.float64], float] | None:
    """An inner outline's centre and widest radius, as (x, y) points, if its radius varies by
    less than `ROUNDISH_MM`: a hole, a nut's hexagon or a spline, made a circle that holds it."""
    c = (points.min(0) + points.max(0)) / 2
    r = np.linalg.norm(points - c, axis=1)
    return (c, float(r.max())) if r.max() - r.min() < ROUNDISH_MM else None
