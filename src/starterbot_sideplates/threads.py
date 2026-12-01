"""A part's threads cut away, each tapped hole left a plain hole at its thread's major diameter.

goBILDA's STEP models a tapped hole's thread as rings of cylinder faces with spiral B-spline faces
between them. A hole is the cylinder faces sharing an axis and a run along it, as `segments` joins
them; a hole with B-spline faces lying around its rings is threaded. Its thread is cut away by a
cylinder `CUT_OVER_MM` wider than its widest ring within `THREAD_DEPTH_MM` of its narrowest, as
long as the thread and `CUT_OVER_MM` more at each end, so the hole keeps its place and length and
loses only its thread.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

HOLE_MAX_RADIUS_MM = 7.1  # goBILDA's 14 mm bore and anything smaller
THREAD_DEPTH_MM = 1.0  # deeper than an M8 coarse thread; a ring wider than this is a counterbore
MIN_RINGS = 4
GAP_MM = 0.1  # faces on one axis further apart than this along it are separate holes
CUT_OVER_MM = 0.05
FILL_OVER_MM = 0.5  # a filled hole's fill is this much wider than its thread
MESH_MM = 0.01


@dataclass
class Piece:
    """One face of a hole: where it runs along the axis, its radii about it, and its points."""

    t0: float
    t1: float
    r0: float
    r1: float
    thread: bool
    pts: NDArray[np.float64]


@dataclass
class Hole:
    """The faces of one hole: `origin` the axis's point nearest the part's origin, `axis` a unit
    vector, and its pieces, rings and thread."""

    origin: NDArray[np.float64]
    axis: NDArray[np.float64]
    pieces: list[Piece] = field(default_factory=list)

    def piece(self, pts: NDArray[np.float64], thread: bool) -> Piece:
        w = pts - self.origin
        t = w @ self.axis
        rho = np.linalg.norm(w - t[:, None] * self.axis, axis=1)
        return Piece(
            float(t.min()), float(t.max()), float(rho.min()), float(rho.max()), thread, pts
        )

    @property
    def threaded(self) -> bool:
        """Whether the hole has a thread: B-spline faces, and at least `MIN_RINGS` rings at two
        radii or more, its crests and roots. A plain hole beside a blend has one ring."""
        rings = [p.r1 for p in self.pieces if not p.thread]
        return (
            any(p.thread for p in self.pieces)
            and len(rings) >= MIN_RINGS
            and len({round(r, 2) for r in rings}) >= 2
        )


def axis_key(origin: NDArray[np.float64], axis: NDArray[np.float64]) -> tuple[float, ...]:
    """A key the same for two cylinders on one axis: the axis's direction, its sign fixed, and
    its point nearest the origin, rounded."""
    d = axis / np.linalg.norm(axis)
    k = int(np.argmax(np.abs(d)))
    if d[k] < 0:
        d = -d
    p = origin - (origin @ d) * d
    return (*np.round(d, 3), *np.round(p, 2))


def segments(spans: list[tuple[float, float]], gap: float = GAP_MM) -> list[list[int]]:
    """The indices of `spans` that join into one run along an axis, overlapping or nearer than
    `gap`, each run in order."""
    order = sorted(range(len(spans)), key=lambda i: spans[i][0])
    runs: list[list[int]] = []
    end = -np.inf
    for i in order:
        if not runs or spans[i][0] > end + gap:
            runs.append([])
            end = -np.inf
        runs[-1].append(i)
        end = max(end, spans[i][1])
    return runs


def lies_around(p: Piece, rings: list[Piece]) -> bool:
    """Whether a B-spline face, as a piece about some axis, lies within a thread's depth of that
    axis's rings, and along their run."""
    return (
        min(r.r0 for r in rings) - THREAD_DEPTH_MM <= p.r0
        and p.r1 <= max(r.r1 for r in rings) + THREAD_DEPTH_MM
        and min(r.t0 for r in rings) - THREAD_DEPTH_MM <= p.t0
        and p.t1 <= max(r.t1 for r in rings) + THREAD_DEPTH_MM
    )


def cutter(hole: Hole) -> tuple[NDArray[np.float64], NDArray[np.float64], float, float]:
    """The cylinder clearing a threaded hole's thread: its base, axis, radius and length.

    Its radius is the thread's major one, the widest ring within a thread's depth of the
    narrowest; a thread face's own radius is not used, since where two holes cross it reaches
    into the other. It runs along the rings and thread faces no wider than that."""
    rings = [p.r1 for p in hole.pieces if not p.thread]
    major = max(r for r in rings if r <= min(rings) + THREAD_DEPTH_MM)
    radius = major + CUT_OVER_MM
    inside = [p for p in hole.pieces if not p.thread and p.r1 <= radius] + [
        p for p in hole.pieces if p.thread
    ]
    t0 = min(p.t0 for p in inside) - CUT_OVER_MM
    t1 = max(p.t1 for p in inside) + CUT_OVER_MM
    return hole.origin + t0 * hole.axis, hole.axis, radius, t1 - t0
