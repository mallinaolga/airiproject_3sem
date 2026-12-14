"""Choose a compatible set of STL components that covers the entire reference."""

from functools import lru_cache

import numpy as np

from .geometry import SearchLimit, collision
from .planning import reference_coverage
from .validation import (check_part, distances_to_assembly, interior_witnesses, material_coverage,
                         validate_assignment, verification_points)


def volume_check(queries, names, reference, tolerance):
    if not reference.closed or not all(queries[name].closed for name in names):
        return dict(checked=False)
    parts_volume = sum(abs(queries[name].mesh.volume) for name in names)
    reference_volume = abs(reference.mesh.volume)
    margin = max(reference_volume * .005, reference.mesh.area * tolerance * 2)
    return dict(checked=True, parts_volume=float(parts_volume), reference_volume=float(reference_volume),
                matches=bool(abs(parts_volume - reference_volume) <= margin))


def _options(queries, candidates, reference, tolerance, settings, budget):
    options = []
    validation_cache = {}
    for name, values in candidates.items():
        for index, value in enumerate(values):
            matrix = value['matrix']
            result = check_part(queries[name], matrix, reference, tolerance, settings.validation_samples, budget)
            validation_cache[name, matrix.tobytes()] = result
            if result['passed']:
                options.append((name, index, matrix, value['score']))
    return options, validation_cache


def _coverage_constraints(options, queries, reference, tolerance, settings, budget):
    surface, features, _ = verification_points(reference, settings.validation_samples)
    boundary = np.vstack([surface, features])
    material = np.empty((0, 3))
    if reference.closed and all(queries[name].closed for name, _, _, _ in options):
        material = interior_witnesses(reference, tolerance, settings.validation_samples, budget)
    supporters = [0] * (len(boundary) + len(material))
    for option, (name, _, matrix, _) in enumerate(options):
        budget.check()
        distances = distances_to_assembly(boundary, queries, {name: matrix}, tolerance, budget)
        hits = distances <= tolerance * 1.5
        if len(material):
            hits = np.r_[hits, material_coverage(queries[name], matrix, material, tolerance, budget)]
        for point in np.flatnonzero(hits):
            supporters[point] |= 1 << option
    return tuple(sorted(set(supporters))), supporters.count(0)


def assign_subset(queries, candidates, reference, tolerance, settings, budget):
    """Search the rarest uncovered reference feature first, then verify the set."""
    options, validation_cache = _options(queries, candidates, reference, tolerance, settings, budget)
    constraints, uncovered = _coverage_constraints(options, queries, reference, tolerance, settings, budget)
    source_options = {}
    for option, (name, _, _, _) in enumerate(options):
        source_options[name] = source_options.get(name, 0) | 1 << option
    rejected = []
    visited = set()
    states = 0

    @lru_cache(maxsize=None)
    def compatible(first, second):
        a, _, a_pose, _ = options[first]
        b, _, b_pose, _ = options[second]
        budget.check()
        return not collision(queries[a], a_pose, queries[b], b_pose, tolerance)

    def visit(pending, available, chosen, chosen_mask):
        nonlocal states
        budget.check()
        if chosen_mask in visited:
            return None
        if states >= settings.max_states:
            raise SearchLimit('state_limit')
        visited.add(chosen_mask)
        states += 1
        if not pending:
            poses = {options[i][0]: options[i][2] for i in chosen}
            volume = volume_check(queries, poses, reference, tolerance)
            if volume.get('matches') is False:
                result = dict(checked=True, passed=False, failure='selected_volume_mismatch', volume=volume)
            else:
                result = validate_assignment(queries, poses, reference, tolerance, settings, budget,
                                             validation_cache)
            if result['passed']:
                return poses, {options[i][0]: options[i][1] for i in chosen}, result
            if len(rejected) < 12:
                rejected.append(dict(parts=sorted(poses), validation=result))
            return None

        viable = min((mask & available for mask in pending), key=int.bit_count)
        ranked = []
        while viable:
            bit = viable & -viable
            viable ^= bit
            option = bit.bit_length() - 1
            rest = tuple(mask for mask in pending if not mask & bit)
            ranked.append((len(rest), -options[option][3], option, bit, rest))
        for _, _, option, bit, rest in sorted(ranked):
            if all(compatible(min(option, i), max(option, i)) for i in chosen):
                name = options[option][0]
                result = visit(rest, available & ~source_options[name], (*chosen, option), chosen_mask | bit)
                if result is not None:
                    return result
        return None

    interrupted = None
    try:
        result = visit(constraints, (1 << len(options)) - 1, (), 0) if not uncovered else None
    except SearchLimit as exc:
        interrupted = str(exc)
        result = None
    if result is None:
        poses, indices = {}, {}
        validation = dict(checked=False, passed=False, reason='no_verified_subset')
    else:
        poses, indices, validation = result
    return poses, dict(states=states, unresolved=[] if result else sorted(queries),
        all_parts_placed=len(poses) == len(queries), reference_verified=result is not None,
        coverage=reference_coverage(queries, poses, reference, tolerance) if result else None,
        independent_validation=validation, candidate_indices=indices, interrupted=interrupted,
        reference_witnesses_without_candidates=uncovered,
        pair_compatibility_checks=compatible.cache_info().currsize, rejected_assignments=rejected)
