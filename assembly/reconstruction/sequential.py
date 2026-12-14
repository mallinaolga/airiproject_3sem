"""Run independent geometry-only assembly searches on existing STEP cases."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path

from .preparation import save_json
from .search import Settings


def assemble_existing_cases(parts_root, output, *, max_seconds=600.0,
                            max_states=10000, max_solutions=8,
                            max_pair_trials=2048, path_steps=24,
                            check_paths=True, max_pair_options=24,
                            max_pair_evaluations=1000, max_branch_candidates=512,
                            max_base_trials=12, max_path_directions=32,
                            evaluate_after_search=True):
    """Assemble anonymous inputs, then optionally evaluate after search.

    Search receives only ``case/input``. Private reference shapes and truth
    poses are opened only after the solver exits and can never affect its
    placements, branch order, or selected solution.
    """
    from .__main__ import solve

    source = Path(parts_root).resolve()
    target = Path(output).resolve()
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"Nonempty output directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    inputs = sorted(source.glob("model_*/case/input"))
    if not inputs:
        raise ValueError(f"No model_*/case/input folders found under {source}")

    settings = Settings(max_seconds=max_seconds, max_states=max_states,
                        max_solutions=max_solutions,
                        max_pair_trials=max_pair_trials, path_steps=path_steps,
                        max_pair_options=max_pair_options,
                        max_pair_evaluations=max_pair_evaluations,
                        max_branch_candidates=max_branch_candidates,
                        max_base_trials=max_base_trials,
                        max_path_directions=max_path_directions,
                        check_paths=check_paths)
    settings.validate()
    results = {}
    for folder in inputs:
        model = folder.parent.parent.name
        model_output = target / model
        try:
            report = solve(folder, model_output, settings)
            results[model] = {
                "status": report["status"],
                "termination": report.get("termination"),
                "installed_parts": report["installed_parts"],
                "requested_parts": report["requested_parts"],
                "elapsed_seconds": report.get("elapsed_seconds"),
                "states": report.get("states"),
                "backtracks": report.get("backtracks"),
                "path_rejections": report.get("path_rejections"),
                "installation_path_checked": report.get("installation_path_checked"),
                "correctness": "not_evaluated_against_reference",
                "output": str(model_output),
            }
        except Exception as exc:
            results[model] = {"status": "error", "reason": str(exc),
                              "output": str(model_output)}
        if evaluate_after_search and results[model].get('status')!='error':
            # Run only after solve/export have completed. Evaluation is kept in
            # a separate report and cannot change the accepted search result.
            try:
                from .evaluation import evaluate
                from .preparation import load_inputs
                case=folder.parent
                reference_dir=case/'private/reference_parts'
                if not reference_dir.is_dir():
                    raise FileNotFoundError(f'Missing post-search reference parts: {reference_dir}')
                truth_path=case/'private/truth.json'
                evaluation=evaluate(load_inputs(folder),report,load_inputs(reference_dir),
                    truth=json.loads(truth_path.read_text(encoding='utf-8')) if truth_path.exists() else None)
                save_json(model_output/'evaluation.json',evaluation)
                results[model].update(
                    post_search_evaluation=True,
                    recovery_status='exact_recovery' if evaluation['matches_reference'] else
                        ('exact_alternative_retained' if evaluation.get('any_retained_alternative_matches') else
                         'geometry_only_candidate_mismatch'),
                    matches_reference=evaluation['matches_reference'],
                    any_retained_alternative_matches=evaluation.get('any_retained_alternative_matches',False),
                    correctness=('selected_solution_matches_reference' if evaluation['matches_reference'] else
                        'exact_alternative_retained_but_not_selected' if evaluation.get('any_retained_alternative_matches') else
                        'selected_solution_does_not_match_reference'),
                    connections_valid=evaluation['connections_valid'],
                    collision_free=evaluation['collision_free'],
                    symmetric_difference_volume=evaluation['symmetric_difference_volume'],
                    evaluation_output=str(model_output/'evaluation.json'))
            except Exception as exc:
                results[model].update(post_search_evaluation=False,
                    evaluation_error=f'{type(exc).__name__}: {exc}')
        search_complete=all(v.get('status')=='complete_candidate' for v in results.values())
        evaluated=evaluate_after_search and all(v.get('post_search_evaluation') for v in results.values())
        exact=evaluated and all(v.get('matches_reference') for v in results.values())
        any_exact=evaluated and all(v.get('matches_reference') or v.get('any_retained_alternative_matches') for v in results.values())
        root_status=('exact_recovery' if exact else 'exact_alternative_retained' if any_exact else
                     'complete_but_not_exact' if search_complete and evaluated else
                     'geometric_candidates_only' if search_complete else 'partial')
        save_json(target / "summary.json", {
            "status": root_status,
            "source": str(source), "output": str(target),
            "per_model_time_limit_seconds": max_seconds,
            "settings": asdict(settings),
            "reference_used_by_search": False,
            "reference_used_for_evaluation": evaluate_after_search,
            "exact_recovery": all(v.get("matches_reference",False) for v in results.values()) if evaluated else None,
            "an_exact_alternative_was_retained_for_every_model": any_exact if evaluated else None,
            "models": results,
        })
    search_complete=all(v.get('status')=='complete_candidate' for v in results.values())
    evaluated=evaluate_after_search and all(v.get('post_search_evaluation') for v in results.values())
    exact=evaluated and all(v.get('matches_reference') for v in results.values())
    any_exact=evaluated and all(v.get('matches_reference') or v.get('any_retained_alternative_matches') for v in results.values())
    status=('exact_recovery' if exact else 'exact_alternative_retained' if any_exact else
            'complete_but_not_exact' if search_complete and evaluated else
            'geometric_candidates_only' if search_complete else 'partial')
    return {"status": status,
            "source": str(source), "output": str(target), "settings": asdict(settings),
            "reference_used_by_search": False,"reference_used_for_evaluation":evaluate_after_search,
            "exact_recovery":all(v.get("matches_reference",False) for v in results.values()) if evaluated else None,
            "an_exact_alternative_was_retained_for_every_model":any_exact if evaluated else None,
            "models": results}
