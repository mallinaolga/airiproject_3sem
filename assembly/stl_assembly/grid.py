"""Bounded best-first disassembly on vertices of a 3D translation lattice."""
from heapq import heappop, heappush

import numpy as np

from .motion import outside


def escape(moving, fixed, tolerance, limit, clear, budget):
    # The origin is the exact fitted pose. A new lattice with half the pitch
    # can enter narrow channels without quantizing the mating coordinates.
    lo = fixed[:, 0].min(axis=0) - moving[1]
    hi = fixed[:, 1].max(axis=0) - moving[0]
    size = np.min(moving[1] - moving[0])
    pitch = max(4 * tolerance, np.max(hi - lo) / 24, size * .5)
    visited = 0
    axes = np.vstack((np.eye(3, dtype=int), -np.eye(3, dtype=int)))
    origin = (0, 0, 0)
    for step, cap in ((pitch, (limit + 1) // 2), (pitch / 2, limit)):
        frontier = [(0., 0, 0, origin)]
        parents = {origin: None}
        while frontier and visited < cap:
            budget.check()
            _, bends, depth, node = heappop(frontier)
            visited += 1
            start = np.asarray(node) * step
            if outside(moving, fixed, start):
                # Drop collinear points, but never shortcut a corner.
                path = [start]
                previous = None
                while parents[node] is not None:
                    parent = parents[node]
                    axis = np.subtract(node, parent)
                    if previous is not None and not np.array_equal(previous, axis):
                        path.append(np.asarray(node) * step)
                    previous = axis
                    node = parent
                return np.array([*path, np.zeros(3)]), visited
            for neighbor in axes + node:
                key = tuple(neighbor)
                if key in parents:
                    continue
                end = neighbor * step
                if not clear(start, end):
                    continue
                parents[key] = node
                distance = min(np.min(hi - end), np.min(end - lo))
                # Prefer continuing straight to skimming a nearer dead-end wall.
                turn = parents[node] is not None and not np.array_equal(
                    neighbor - node, np.subtract(node, parents[node]))
                turns = bends + int(turn)
                cost = .35 * (depth + 1) + 2 * turns + max(0., distance / step)
                heappush(frontier, (cost, turns, depth + 1, key))
    return None, visited
