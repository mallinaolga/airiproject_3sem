"""Reference-bearing source preparation. The search worker receives ONLY input/*.step."""
from dataclasses import asdict
from pathlib import Path
import json
import cadquery as cq
from assembly.design.assembly_source import generate_source, decomposition_history
from assembly.design.assembly_geometry import AssemblySettings, require_solid
from assembly.design.decomposition import DecompositionSettings, decompose_geometry
from assembly.design.decomposition_assembly import assemble_partition_with_retries
from assembly.design.decomposition_export import export_geometry
from assembly.joints.joint_design import materialize
from .preparation import prepare, save_json, load_inputs

CONNECTIONS = ('auto','all','groove','mortise_tenon','dovetail','bolted','combined',
               'pinned','tongue_groove_stop','bayonet','threaded','snap_fit')


def build_case(target, seed, *, connection='auto', profile='auto', config=None,
               decomposition=None, geometry=None, joint_attempts=1, shuffle_seed=None):
    target=Path(target)
    if target.exists() and any(target.iterdir()): raise FileExistsError(target)
    target.mkdir(parents=True,exist_ok=True)
    geometry=geometry or AssemblySettings()
    decomposition=decomposition or DecompositionSettings()
    report=dict(status='running',stage='source',seed=seed,connection=connection,profile=profile,
                geometry=asdict(geometry),decomposition=asdict(decomposition))
    save_json(target/'pipeline.json',report)
    try:
        source_failures=[]
        for source_attempt in range(1,4):
            source_seed=seed if source_attempt==1 else seed+source_attempt-1
            try:
                original,parameters,program=generate_source(source_seed,config=config,complexity='decomposition')
                original=require_solid(original,'CADGen source')
                break
            except Exception as error:
                source_failures.append(dict(seed=source_seed,error=f'{type(error).__name__}: {error}'))
        else: raise ValueError(f'No single-solid CADGen source in three deterministic attempts: {source_failures}')
        cq.exporters.export(original,str(target/'original.step'))
        (target/'source.py').write_text(program,encoding='utf-8')
        save_json(target/'source_parameters.json',parameters)
        report.update(source_seed=source_seed,source_failures=source_failures)
        report['stage']='decomposition'; save_json(target/'pipeline.json',report)
        state=decompose_geometry(original,decomposition,history=decomposition_history(parameters))
        export_geometry(state,target/'geometry',decomposition,parameters,program)
        report.update(stage='joints',raw_components=len(state.raw)); save_json(target/'pipeline.json',report)
        assemble_partition_with_retries(state,seed,geometry,decomposition,connection,profile,
            check_sequence=False,joint_attempts=joint_attempts,
            attempt_callback=lambda n,r:save_json(target/'private/joint_attempts'/f'{n:03d}.json',r))
        save_json(target/'private/assembly_report.json',state.assembly)
        if not state.assembly['success']: raise ValueError(state.assembly.get('reason','Joint generation failed'))
        parts=materialize(state.raw,state.joints,geometry)
        # Truth stays outside the anonymous input folder and solver arguments.
        save_json(target/'private/generated_joints.json',[j.metadata() for j in state.joints])
        prepare(parts,target/'case',seed if shuffle_seed is None else shuffle_seed,original,
                dict(generator='CADGen',decomposition='decompose_geometry',joint_generation='assemble_partition_with_retries'))
        report.update(status='prepared',stage='prepared',components=len(parts),
            generated_types=[j.parameters.get('joint_type',j.parameters['type']) for j in state.joints])
    except Exception as error:
        report.update(status='failed',error=f'{type(error).__name__}: {error}')
        save_json(target/'pipeline.json',report)
        raise
    save_json(target/'pipeline.json',report)
    return report


def run_pipeline(target,seed,settings,**kwargs):
    from .__main__ import solve
    from .evaluation import evaluate
    target=Path(target)
    report=build_case(target,seed,**kwargs)
    try:
        report['stage']='search'; save_json(target/'pipeline.json',report)
        search=solve(target/'case/input',target/'result',settings)
        report['stage']='evaluation'; save_json(target/'pipeline.json',report)
        result=evaluate(load_inputs(target/'case/input'),search,load_inputs(target/'case/private/reference_parts'),
            truth=json.loads((target/'case/private/truth.json').read_text(encoding='utf-8')))
        save_json(target/'result/evaluation.json',result)
        report.update(status='complete',stage='complete',installed=search['installed_parts'],
            search_termination=search['termination'],matches_reference=result['matches_reference'],
            installation_path_checked=search.get('installation_path_checked',False),
            continuous_path_proven=False)
    except Exception as error:
        report.update(status='failed',error=f'{type(error).__name__}: {error}')
        save_json(target/'pipeline.json',report)
        raise
    save_json(target/'pipeline.json',report)
    return report


def restore_existing(assembly,target,shuffle_seed,settings):
    """Reconstruct a previously verified assembly from anonymously scattered STEP bodies."""
    from .__main__ import solve
    from .evaluation import evaluate
    from .preparation import from_assembly,load_inputs,prepare
    from assembly.design.geometry_analysis import load_part
    assembly=Path(assembly).resolve(); target=Path(target).resolve()
    meta=json.loads((assembly/'metadata.json').read_text(encoding='utf-8'))
    if not meta.get('success'):
        raise ValueError('Source must have successful checked geometry and joints')
    profiles=sorted({j.get('parameters',{}).get('profile',{}).get('kind') for j in meta.get('joints',[])
                     if j.get('parameters',{}).get('profile',{}).get('kind')})
    truth_parts=from_assembly(assembly)
    original=load_part(assembly/'original.step') if (assembly/'original.step').exists() else None
    case=target/'case'
    prepare(truth_parts,case,shuffle_seed,original,dict(source_assembly=str(assembly),
        source_success=True,source_sequence_checked=bool(meta.get('checks',{}).get('assembly_sequence_checked')),
        source_trajectory_status=meta.get('trajectories',{}).get('status'),profiles=profiles))
    # Solver receives the input folder only; no metadata, graph, or path is passed.
    search=solve(case/'input',target/'result',settings)
    evaluation=evaluate(load_inputs(case/'input'),search,load_inputs(case/'private/reference_parts'),
        truth=json.loads((case/'private/truth.json').read_text(encoding='utf-8')),
        max_seconds=settings.max_seconds)
    save_json(target/'result/evaluation.json',evaluation)
    report=dict(status=search['status'],source=str(assembly),parts=len(truth_parts),
        installed=search['installed_parts'],profiles=profiles,termination=search['termination'],
        matches_reference=evaluation['matches_reference'],path_checked=search.get('installation_path_checked',False),
        path_status='sampled_clear' if search.get('installation_path_checked') else 'not_checked_or_no_complete_sequence',
        source_trajectory_status=meta.get('trajectories',{}).get('status'),
        reference_used_by_search=False)
    save_json(target/'restore_report.json',report)
    return report
