"""Bounded pose suggestions from anonymous meshes. Only the agent commits a choice."""

from itertools import islice, permutations, product

import numpy as np

from assembly.stl_assembly.face_matching import match_faces
from assembly.stl_assembly.geometry import MeshQuery, SearchLimit, Settings, rigid_fit, transform
from assembly.stl_assembly.registration import ReferenceFeatures, reference_components, register
from assembly.stl_assembly.triangle_layout import _edge_lengths, _fit_block


def seeds(table, mesh, budget):
    # A rare, wide triangle is more informative than a repeated flange face.
    yield np.eye(4)
    indices = np.argsort(-mesh.area_faces)[:32]
    lengths = _edge_lengths(mesh.triangles[indices])
    counts = table.edges.query_ball_point(lengths, 2 * table.tol, p=np.inf, return_length=True)
    valid = np.flatnonzero(counts)
    if not len(valid):
        return
    pivot = min(valid, key=lambda i: (counts[i], i))
    face = mesh.triangles[indices[pivot]]
    matches = sorted(table.edges.query_ball_point(lengths[pivot], 2 * table.tol, p=np.inf))
    # Spread the bounded search across the reference, including its last block.
    for i in np.linspace(0, len(matches) - 1, min(128, len(matches)), dtype=int):
        budget.check()
        tri = table.target.triangles[matches[i]]
        for order in permutations(range(3)):
            paired = tri[list(order)]
            matrix = rigid_fit(face, paired)
            if np.linalg.norm(transform(face, matrix) - paired, axis=1).max() <= 2 * table.tol:
                yield matrix


def polish(table, vertices, matrix):
    """Search local translation grid vertices, then fit without coordinate rounding."""
    moved = transform(vertices, matrix)
    distance, ids = table.vertices.query(moved)
    if distance.max() > table.tol:
        offsets = np.array(list(product((-1, 0, 1), repeat=3))) * table.tol
        sample = moved[::max(1, len(moved) // 64)]
        errors = table.vertices.query(sample[None] + offsets[:, None])[0]
        shift = offsets[errors.max(axis=1).argmin()]
        _, ids = table.vertices.query(moved + shift)
    fitted = rigid_fit(vertices, table.target.vertices[ids])
    error = np.linalg.norm(transform(vertices, fitted) - table.target.vertices[ids], axis=1)
    if error.max() < np.linalg.norm(moved - table.target.vertices[ids], axis=1).max():
        return fitted
    return matrix


def block_placements(table, mesh, budget, occupied):
    """Use preserved facet order as a fast seed, never as evidence by itself."""
    source = mesh.triangles
    target = table.target.triangles
    sample = np.r_[mesh.area_faces.argmax(), np.linspace(0, len(source) - 1,
                                                        min(len(source), 32), dtype=int)]
    signatures = _edge_lengths(source[sample])
    limit = table.tol / 4
    counts = table.edges.query_ball_point(signatures, 2 * limit, p=np.inf, return_length=True)
    pivot = counts.argmin()
    starts = np.asarray(table.edges.query_ball_point(
        signatures[pivot], 2 * limit, p=np.inf), dtype=int) - sample[pivot]
    starts = starts[(starts >= 0) & (starts <= len(target) - len(source))]
    for j in np.argsort(counts):
        if not len(starts):
            return
        lengths = table.edges.data[starts + sample[j]]
        starts = starts[np.max(np.abs(lengths - signatures[j]), axis=1) <= 2 * limit]
    for start in sorted(starts.tolist(), key=lambda i: (i in occupied, i)):
        budget.check()
        stop = start + len(source)
        fit = _fit_block(source, target[start:stop], sample, limit)
        if fit is not None:
            yield frozenset(range(start, stop)), fit[0], fit[1]


def placements(table, mesh, budget, occupied):
    if len(mesh.faces) > len(table.target.faces):
        return
    blocks = list(islice(block_placements(table, mesh, budget, occupied), table.choices))
    if blocks:
        yield from blocks
        return
    sample = mesh.vertices[np.linspace(0, len(mesh.vertices) - 1, min(48, len(mesh.vertices)), dtype=int)]
    seen = set()
    for matrix in seeds(table, mesh, budget):
        if table.vertices.query(transform(sample, matrix))[0].max() > 5 * table.tol:
            continue
        matrix = polish(table, mesh.vertices, matrix)
        points = transform(mesh.vertices, matrix)
        error = table.vertices.query(points)[0].max()
        if error > table.tol:
            continue
        faces = transform(mesh.triangles, matrix)
        # Reject wrong flips cheaply before checking multiplicity and all corners.
        if table.centers.query(faces.mean(axis=1))[0].max() > table.tol:
            continue
        ids = match_faces(faces, table.target.triangles, table.tol, budget, table.centers)
        if (ids < 0).any():
            continue
        region = frozenset(ids.tolist())
        if region in seen:
            continue
        seen.add(region)
        yield region, matrix, float(error)
        if len(seen) >= max(table.choices, min(len(table.parts), 32)):
            break


def suggestions(table, budget, metric="triangles"):
    """Number equivalent regions consistently so copies can choose different slots."""
    catalog = {key: [] for key in table.parts}
    regions = {}
    occupied = set()
    for key in sorted(table.parts, key=lambda k: -len(table.parts[k].faces)):
        try:
            budget.check()
            choices = list(placements(table, table.parts[key], budget, occupied))
        except SearchLimit:
            return catalog
        # Prefer unused patches for identical components. This is only a ranking.
        choices.sort(key=lambda c: (len(occupied.intersection(c[0])), c[2], min(c[0])))
        options = []
        for region, matrix, error in choices[:table.choices]:
            slot = regions.setdefault(region, len(regions))
            table.slots[key, slot] = matrix
            options.append(dict(slot=slot, max_error=float(f"{error:.4g}")))
        if choices:
            occupied.update(choices[0][0])
        catalog[key] = options
    if metric == "surface" and not all(catalog.values()):
        try:
            surface_options(table, catalog, budget)
        except SearchLimit:
            pass  # Keep the completed suggestions for other parts.
    return catalog


def surface_options(table, catalog, budget):
    """Provide sampled fits for remeshed components without claiming facet equality."""
    budget.check()
    target = MeshQuery(table.target)
    prepared = ReferenceFeatures(table.target)
    shells = reference_components(table.target)
    settings = Settings(max_candidates=table.choices, max_triangle_seeds=128, samples=96)
    next_slot = 1 + max((s for _, s in table.slots), default=-1)
    destinations = []
    for key, options in catalog.items():
        budget.check()
        if options:
            continue
        query = MeshQuery(table.parts[key], settings.samples)
        fits, _ = register(query, target, shells, table.tol, settings, budget, prepared)
        for fit in fits:
            matrix = fit["matrix"]
            center = transform(query.mesh.centroid, matrix)
            # Concentric components can share a center without sharing a location.
            points = transform(query.mesh.vertices, matrix)
            bounds = np.array([points.min(axis=0), points.max(axis=0)])
            slot = next((s for c, box, s in destinations
                         if np.linalg.norm(center - c) <= table.tol
                         and np.max(np.abs(box - bounds)) <= table.tol), None)
            if slot is None:
                slot = next_slot
                next_slot += 1
                destinations.append((center, bounds, slot))
            if (key, slot) not in table.slots:
                table.slots[key, slot] = matrix
                options.append(dict(slot=slot, surface_rms=fit["surface_rms"]))
