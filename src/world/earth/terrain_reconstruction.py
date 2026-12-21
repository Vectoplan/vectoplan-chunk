"""Bounded, seam-invariant reconstruction of nearest-point DGM samples.

This is a derived terrain surface, not a change to the survey source. Query a
two-sample halo on a world-aligned lattice so neighbours use identical inputs.
The positive binomial kernel preserves planes and cannot overshoot elevations.
"""
from __future__ import annotations

import math

RECONSTRUCTION = 'world-lattice-binomial5.v1'
WEIGHTS = (1, 4, 6, 4, 1)


def sample_axis(size: int, step: float, origin: int) -> list[float]:
    return [round(i * step - origin, 9)
            for i in range(math.floor(origin / step) - 2,
                           math.ceil((origin + size) / step) + 3)]


def reconstruct_samples(samples, axis_x, axis_z):
    heights, gradients = {}, {}
    for z in range(2, len(axis_z) - 2):
        for x in range(2, len(axis_x) - 2):
            total = weight = dx = dz = 0.0
            complete = True
            for j, wz in enumerate(WEIGHTS):
                for i, wx in enumerate(WEIGHTS):
                    value = samples.get((x + i - 2, z + j - 2))
                    if value is None or not math.isfinite(value):
                        complete = False
                        continue
                    w = wx * wz
                    total += value * w
                    weight += w
                    dx += value * (-1, -2, 0, 2, 1)[i] * wz
                    dz += value * (-1, -2, 0, 2, 1)[j] * wx
            if weight:
                heights[x, z] = total / weight
                if complete:
                    gradients[x, z] = (dx / (128 * (axis_x[x+1] - axis_x[x])),
                                       dz / (128 * (axis_z[z+1] - axis_z[z])))
    # Discard the query halo; it must never become an interpolation endpoint.
    return ({(x-2, z-2): h for (x, z), h in heights.items()},
            {(x-2, z-2): g for (x, z), g in gradients.items()},
            axis_x[2:-2], axis_z[2:-2])
