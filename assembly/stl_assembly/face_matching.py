"""One-to-one STL facet correspondences, independent of vertex winding and file order."""
from itertools import permutations

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching
from scipy.spatial import cKDTree


def match_faces(actual, target, tolerance, budget, index=None):
    """Match triangle multisets even if facet order and vertex winding changed."""
    if index is None:
        index = cKDTree(target.mean(axis=1))
    centers = actual.mean(axis=1)
    rows, columns = [], []
    for start in range(0, len(actual), 1024):
        budget.check()
        groups = index.query_ball_point(centers[start:start+1024], tolerance)
        counts = [len(group) for group in groups]
        if not sum(counts):
            continue
        left = np.repeat(np.arange(len(groups)) + start, counts)
        right = np.concatenate(groups).astype(int)
        match = np.zeros(len(left), dtype=bool)
        for corners in permutations(range(3)):
            delta = actual[left] - target[right][:, corners]
            match |= (np.linalg.norm(delta, axis=2) <= tolerance).all(axis=1)
        rows.extend(left[match])
        columns.extend(right[match])
    graph = csr_matrix((np.ones(len(rows)), (rows, columns)), shape=(len(actual), len(target)))
    return maximum_bipartite_matching(graph, perm_type="column")
