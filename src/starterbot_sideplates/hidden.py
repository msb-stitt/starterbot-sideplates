"""Which of an assembly's solids can be seen from outside it.

Each solid's triangles are sampled at points `SPACING_MM` apart, and the points are projected from
each of `directions()`, onto cells `CELL_MM` across. In each cell the point nearest the viewer wins.
A solid that wins no cell from any direction is hidden: a gearbox's gears, a roller's bearing.
Something seen only through a gap narrower than a cell counts as hidden.
"""

from __future__ import annotations

from collections import Counter

import numpy as np
from numpy.typing import NDArray

CELL_MM = 0.7
SPACING_MM = 0.3

Mesh = tuple[NDArray[np.float64], NDArray[np.int64]]


def directions() -> NDArray[np.float64]:
    """The 26 directions to a cube's faces, edges and corners, as unit vectors."""
    d = np.array(
        [
            (x, y, z)
            for x in (-1, 0, 1)
            for y in (-1, 0, 1)
            for z in (-1, 0, 1)
            if (x, y, z) != (0, 0, 0)
        ],
        float,
    )
    return d / np.linalg.norm(d, axis=1, keepdims=True)


def sample(
    verts: NDArray[np.float64], tris: NDArray[np.int64], spacing: float
) -> NDArray[np.float64]:
    """Points across each triangle about `spacing` apart, as many as its area needs: steps along
    its longest edge, in rows up to its height, so a long thin triangle takes few."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    edges = np.stack(
        [
            np.linalg.norm(b - a, axis=1),
            np.linalg.norm(c - b, axis=1),
            np.linalg.norm(a - c, axis=1),
        ],
        axis=1,
    )
    k = np.argmax(edges, axis=1)
    corners = np.stack([a, b, c], axis=1)
    rows = np.arange(len(tris))
    p, q, r = corners[rows, k], corners[rows, (k + 1) % 3], corners[rows, (k + 2) % 3]
    length = edges[rows, k]
    height = np.linalg.norm(np.cross(q - p, r - p), axis=1) / np.maximum(length, 1e-12)
    n_len = np.maximum(1, np.ceil(length / spacing)).astype(np.int64)
    n_ht = np.maximum(1, np.ceil(height / spacing)).astype(np.int64)
    row_tri = np.repeat(rows, n_ht + 1)
    row_start = np.repeat(np.cumsum(n_ht + 1) - (n_ht + 1), n_ht + 1)
    j = np.arange(len(row_tri)) - row_start
    beta = j / n_ht[row_tri]
    count = np.floor(n_len[row_tri] * (1 - beta) + 1e-9).astype(np.int64) + 1
    pt_tri = np.repeat(row_tri, count)
    pt_start = np.repeat(np.cumsum(count) - count, count)
    alpha = (np.arange(len(pt_tri)) - pt_start) / n_len[pt_tri]
    beta = np.repeat(beta, count)
    pts = p[pt_tri] + alpha[:, None] * (q - p)[pt_tri] + beta[:, None] * (r - p)[pt_tri]
    return np.concatenate([pts, verts[np.unique(tris)]])


def visible(meshes: list[Mesh], cell: float = CELL_MM, spacing: float = SPACING_MM) -> set[int]:
    """The indices of `meshes` seen from at least one of `directions()`."""
    pts, owner = [], []
    for i, (v, t) in enumerate(meshes):
        if len(t):
            p = sample(v, t, spacing)
            pts.append(p)
            owner.append(np.full(len(p), i))
    if not pts:
        return set()
    p, who = np.concatenate(pts), np.concatenate(owner)
    seen: set[int] = set()
    for d in directions():
        u = np.cross(d, [0.0, 0.0, 1.0] if abs(d[2]) < 0.9 else [1.0, 0.0, 0.0])
        u /= np.linalg.norm(u)
        v = np.cross(d, u)
        cu = np.floor(p @ u / cell).astype(np.int64)
        cv = np.floor(p @ v / cell).astype(np.int64)
        depth = p @ d
        key = (cu - cu.min()) * (cv.max() - cv.min() + 1) + (cv - cv.min())
        order = np.lexsort((-depth, key))
        first = order[np.r_[True, key[order][1:] != key[order][:-1]]]
        seen.update(int(i) for i in np.unique(who[first]))
    return seen


def removable(
    occurrences: Counter[str], hidden: dict[str, Counter[str]], reach: Counter[str]
) -> set[str]:
    """The components hidden at every place the robot holds them.

    `occurrences` counts each component's places in the robot; `hidden[d]` counts the places
    within assembly `d` where each is hidden; `reach` counts the places the robot holds each `d`.
    A component inside a shared sub-assembly is removed only when every copy of it is hidden."""
    got: Counter[str] = Counter()
    for d, h in hidden.items():
        for c, n in h.items():
            got[c] += n * reach[d]
    return {c for c, n in got.items() if n == occurrences[c]}
