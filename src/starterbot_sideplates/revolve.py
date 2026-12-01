"""A plain solid of revolution in place of a wheel or tire: its tread gone, its outline kept.

The axis is the part's principal axis of inertia whose moment differs most from the other two.
Along it the part is cut into `BINS` slices; in each, the outer radius is the largest distance of
the part's mesh from the axis and the inner radius the smallest. Revolving that profile gives the
envelope the part sweeps as it turns, so a clearance to it is a clearance to the part.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

BINS = 16
ON_AXIS_MM = 0.5  # an inner radius smaller than this is taken as solid to the axis


def profile(
    points: NDArray[np.float64], origin: NDArray[np.float64], axis: NDArray[np.float64], bins: int
) -> list[tuple[float, float, float]]:
    """(t, inner radius, outer radius) at each slice's edge along `axis` from `origin`.

    Each edge takes the larger outer and the smaller inner radius of the slices it bounds, so the
    revolved profile holds every point."""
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
    filled = np.isfinite(r_out)
    r_out[~filled] = np.max(r_out[filled])
    r_in[~filled] = np.min(r_in[filled])
    out = []
    for e in range(bins + 1):
        near = [s for s in (e - 1, e) if 0 <= s < bins]
        inner = min(r_in[s] for s in near)
        out.append(
            (
                float(edges[e]),
                0.0 if inner < ON_AXIS_MM else float(inner),
                float(max(r_out[s] for s in near)),
            )
        )
    return out


def odd_axis(moments: tuple[float, float, float]) -> int:
    """Which of three principal moments is the axis of symmetry: the one unlike the other two."""
    m = np.array(moments, float)
    return int(np.argmax([abs(m[i] - np.mean(np.delete(m, i))) for i in range(3)]))
