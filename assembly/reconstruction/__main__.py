"""CLI with an isolated, wall-clock bounded geometry-only solver worker."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
from .preparation import load_inputs, save_json
from .search import Settings, reconstruct
from .export import export_result


def solve(input_folder, output, settings):
    settings.validate(); output=Path(output).resolve()
    if output.exists() and any(output.iterdir()): raise FileExistsError(f'Nonempty result directory: {output}')
    output.mkdir(parents=True,exist_ok=True)
    save_json(output/'settings.json',asdict(settings))
    command=[sys.executable,'-m','assembly.reconstruction','_worker','--input',str(Path(input_folder).resolve()),
             '--output',str(output),'--settings',str(output/'settings.json')]
    with (output/'worker.log').open('w',encoding='utf-8') as log:
        process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT)
        try: process.wait(timeout=settings.max_seconds+10)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()
            checkpoint=output/'search.json'
            if not checkpoint.exists(): raise RuntimeError('Worker timed out before initial checkpoint; see worker.log')
            report=json.loads(checkpoint.read_text(encoding='utf-8'))
            report.update(termination='hard_time_limit',status='complete_candidate' if report['installed_parts']==report['requested_parts'] else 'partial')
            save_json(checkpoint,report)
    if process.returncode and not (output/'search.json').exists():
        raise RuntimeError(f'Solver failed with code {process.returncode}; see {output / "worker.log"}')
    report=json.loads((output/'search.json').read_text(encoding='utf-8'))
    if report['status']=='searching':
        report.update(status='complete_candidate' if report['installed_parts']==report['requested_parts'] else 'partial',
                      termination='worker_failure',worker_exit_code=process.returncode)
    export_result(load_inputs(input_folder),report,output)
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description='Geometry-only sequential assembly with bounded search')
    commands=parser.add_subparsers(dest='command',required=True)
    prep=commands.add_parser('prepare')
    source=prep.add_mutually_exclusive_group(required=True)
    source.add_argument('--parts',type=Path); source.add_argument('--assembly',type=Path)
    source.add_argument('--source-seed',type=int)
    prep.add_argument('--output',type=Path,required=True); prep.add_argument('--seed',type=int,default=42)
    for name in ('solve','benchmark','run','restore'):
        p=commands.add_parser(name); p.add_argument('--output',type=Path,required=True)
        if name=='solve': p.add_argument('--input',type=Path,required=True)
        p.add_argument('--max-seconds',type=float,default=30)
        p.add_argument('--max-states',type=int,default=200)
        p.add_argument('--max-solutions',type=int,default=3)
        p.add_argument('--max-pair-trials',type=int,default=256)
        p.add_argument('--max-pair-options',type=int,default=24)
        p.add_argument('--max-pair-evaluations',type=int,default=512)
        p.add_argument('--max-branch-candidates',type=int,default=96)
        p.add_argument('--max-base-trials',type=int,default=3)
        p.add_argument('--path-steps',type=int,default=16)
        p.add_argument('--max-path-directions',type=int,default=32)
        p.add_argument('--no-path-check',action='store_true',help='Explicit geometry-only exploratory mode')
        if name=='run':
            from .pipeline import CONNECTIONS
            from assembly.design.assembly_profiles import ASSEMBLY_PROFILE_TYPES
            p.add_argument('--seed',type=int,default=102)
            p.add_argument('--shuffle-seed',type=int)
            p.add_argument('--connection',choices=CONNECTIONS,default='auto')
            p.add_argument('--profile',choices=('auto',*ASSEMBLY_PROFILE_TYPES),default='auto')
            p.add_argument('--config',type=Path)
            p.add_argument('--max-depth',type=int,default=4)
            p.add_argument('--max-candidates',type=int,default=64)
            p.add_argument('--max-operations',type=int,default=1500)
            p.add_argument('--joint-attempts',type=int,default=1)
        if name=='restore':
            p.add_argument('--assembly',type=Path,required=True,help='Existing successful assembly directory containing metadata.json and component STEP files')
            p.add_argument('--shuffle-seed',type=int,default=42)
    ev=commands.add_parser('evaluate'); ev.add_argument('--case',type=Path,required=True)
    ev.add_argument('--result',type=Path,required=True)
    worker=commands.add_parser('_worker'); worker.add_argument('--input',type=Path,required=True)
    worker.add_argument('--output',type=Path,required=True); worker.add_argument('--settings',type=Path,required=True)
    grooves=commands.add_parser('grooves',help='Detect and rank open groove entrances in individual STEP parts')
    grooves.add_argument('--parts',type=Path,required=True); grooves.add_argument('--output',type=Path,required=True)
    pairs=commands.add_parser('groove-candidates',help='Search every part pair for matching groove/entry profiles')
    pairs.add_argument('--parts-root',type=Path,required=True,
                       help='A STEP parts folder or root containing model*/case/private/reference_parts folders')
    pairs.add_argument('--output',type=Path,required=True)
    pairs.add_argument('--max-seconds',type=float,default=300)
    pairs.add_argument('--max-pair-trials',type=int,default=128)
    pairs.add_argument('--max-pair-options',type=int,default=6)
    profile_pairs=commands.add_parser('profile-pairs',help='Detect complementary groove/tongue profiles and export fitted pair STLs')
    profile_pairs.add_argument('--parts',type=Path,required=True,help='Assembly folder with individual part_N.step files')
    profile_pairs.add_argument('--output',type=Path,required=True)
    profile_pairs.add_argument('--max-seconds',type=float,default=300)
    profile_pairs.add_argument('--max-pair-trials',type=int,default=96)
    profile_pairs.add_argument('--max-pair-options',type=int,default=12)
    profile_pairs.add_argument('--count',type=int,default=10,help='Maximum number of ranked STL pair hypotheses to export')
    sequential=commands.add_parser('sequential',help='Try sequential geometry-only assembly for existing anonymous model inputs')
    sequential.add_argument('--parts-root',type=Path,required=True,
                            help='Root containing model_*/case/input folders')
    sequential.add_argument('--output',type=Path,required=True)
    sequential.add_argument('--max-seconds',type=float,default=600)
    sequential.add_argument('--max-states',type=int,default=10000)
    sequential.add_argument('--max-solutions',type=int,default=8)
    sequential.add_argument('--max-pair-trials',type=int,default=2048)
    sequential.add_argument('--max-pair-options',type=int,default=24)
    sequential.add_argument('--max-pair-evaluations',type=int,default=1000)
    sequential.add_argument('--max-branch-candidates',type=int,default=512)
    sequential.add_argument('--max-base-trials',type=int,default=12)
    sequential.add_argument('--path-steps',type=int,default=24)
    sequential.add_argument('--max-path-directions',type=int,default=32,
                            help='Maximum distinct geometry-derived approach directions tested per candidate')
    sequential.add_argument('--no-path-check',action='store_true')
    sequential.add_argument('--evaluate-after-search',dest='evaluate_after_search',action='store_true',
                            help='After each search finishes, compare its result with private reference data; never feeds it to the solver')
    sequential.add_argument('--no-reference-evaluation',dest='evaluate_after_search',action='store_false')
    sequential.set_defaults(evaluate_after_search=True)
    meshes=commands.add_parser('export-stl',help='Export STL snapshots from an existing reconstruction without rerunning the solver')
    meshes.add_argument('--input',type=Path,required=True,help='STEP input parts folder used by the saved search')
    meshes.add_argument('--result',type=Path,required=True,help='Existing reconstruction output folder with search.json')
    args=parser.parse_args(argv)
    if args.command=='prepare':
        from .preparation import prepare,from_assembly,generated_parts
        original=None; provenance={}
        if args.source_seed is not None:
            parts,original,parameters,program=generated_parts(args.source_seed)
            provenance=dict(source_seed=args.source_seed,parameters=parameters)
        else:
            parts=from_assembly(args.assembly) if args.assembly else load_inputs(args.parts)
            if args.assembly and (args.assembly/'original.step').exists():
                from assembly.design.geometry_analysis import load_part
                original=load_part(args.assembly/'original.step')
                provenance=dict(assembly=str(args.assembly),reference='components after joint creation')
        prepare(parts,args.output,args.seed,original,provenance)
        if args.source_seed is not None: (args.output/'source.py').write_text(program,encoding='utf-8')
        print(args.output)
    elif args.command=='_worker':
        settings=Settings(**json.loads(args.settings.read_text(encoding='utf-8')))
        reconstruct(load_inputs(args.input),settings,lambda report:save_json(args.output/'search.json',report))
    elif args.command=='evaluate':
        from .evaluation import evaluate
        report=json.loads((args.result/'search.json').read_text(encoding='utf-8'))
        truth_path=args.case/'private/truth.json'
        result=evaluate(load_inputs(args.case/'input'),report,load_inputs(args.case/'private/reference_parts'),
            truth=json.loads(truth_path.read_text(encoding='utf-8')) if truth_path.exists() else None)
        save_json(args.result/'evaluation.json',result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.command=='restore':
        from .pipeline import restore_existing
        result=restore_existing(args.assembly,args.output,args.shuffle_seed,
            Settings(max_seconds=args.max_seconds,max_states=args.max_states,max_solutions=args.max_solutions,
                     max_pair_trials=args.max_pair_trials,path_steps=args.path_steps,
                     max_path_directions=args.max_path_directions,check_paths=not args.no_path_check))
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif args.command=='grooves':
        from .grooves import find_grooves
        rows=[]
        for name,shape in load_inputs(args.parts).items():
            found=find_grooves(shape)
            rows.append(dict(part=name,selected=found[0] if found else None,candidates=found))
        save_json(args.output,dict(source=str(args.parts),geometry_only=True,parts=rows,
            note='Candidate rankings from open section concavity. They are hypotheses, not confirmed joints.'))
        print(f"Scanned {len(rows)} parts; {sum(x['selected'] is not None for x in rows)} have groove candidates; {args.output}")
    elif args.command=='groove-candidates':
        from .groove_candidates import search_part_root
        report=search_part_root(args.parts_root,max_seconds=args.max_seconds,
            max_pair_trials=args.max_pair_trials,max_pair_options=args.max_pair_options)
        save_json(args.output,report)
        print(json.dumps({"status":report["status"],"models":{
            name:{"status":model.get("status"),"counts":model.get("counts"),
                  "parts":len(model.get("parts",{}))}
            for name,model in report["models"].items()}},ensure_ascii=False,indent=2))
    elif args.command=='profile-pairs':
        from .profile_pairs import run_profile_pair_detection
        report=run_profile_pair_detection(args.parts,args.output,
            max_seconds=args.max_seconds,max_pair_trials=args.max_pair_trials,
            max_pair_options=args.max_pair_options,max_exports=args.count)
        print(json.dumps({"status":report["status"],"parts_scanned":report["parts_scanned"],
            "counts":report["counts"],"stl_files_written":report["stl_files_written"],
            "elapsed_seconds":report["elapsed_seconds"],"output_folder":report["output_folder"],
            "pairs":[{"file":row["file"],"parts":[row["part_a"],row["part_b"]],
                      "profile_family":row["profile_family"],
                      "recognized_profiles":row["recognized_profiles"]}
                     for row in report["stl_pairs"]]},ensure_ascii=False,indent=2))
    elif args.command=='sequential':
        from .sequential import assemble_existing_cases
        report=assemble_existing_cases(args.parts_root,args.output,max_seconds=args.max_seconds,
            max_states=args.max_states,max_solutions=args.max_solutions,
            max_pair_trials=args.max_pair_trials,path_steps=args.path_steps,
            check_paths=not args.no_path_check,max_pair_options=args.max_pair_options,
            max_pair_evaluations=args.max_pair_evaluations,
            max_branch_candidates=args.max_branch_candidates,max_base_trials=args.max_base_trials,
            max_path_directions=args.max_path_directions,
            evaluate_after_search=args.evaluate_after_search)
        print(json.dumps(report,ensure_ascii=False,indent=2))
    elif args.command=='export-stl':
        report=json.loads((args.result/'search.json').read_text(encoding='utf-8'))
        from .export import export_stl_views
        result=export_stl_views(load_inputs(args.input),report,args.result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    else:
        settings=Settings(max_seconds=args.max_seconds,max_states=args.max_states,max_solutions=args.max_solutions,
                          max_pair_trials=args.max_pair_trials,max_pair_options=args.max_pair_options,
                          max_pair_evaluations=args.max_pair_evaluations,
                          max_branch_candidates=args.max_branch_candidates,max_base_trials=args.max_base_trials,
                          path_steps=args.path_steps,max_path_directions=args.max_path_directions,
                          check_paths=not args.no_path_check)
        if args.command=='run':
            from .pipeline import run_pipeline
            from assembly.design.decomposition import DecompositionSettings
            result=run_pipeline(args.output,args.seed,settings,connection=args.connection,profile=args.profile,
                config=args.config,shuffle_seed=args.shuffle_seed,joint_attempts=args.joint_attempts,
                decomposition=DecompositionSettings(max_depth=args.max_depth,max_candidates=args.max_candidates,
                    max_operations=args.max_operations))
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return
        if args.command=='benchmark':
            from .examples import benchmark
            benchmark(args.output,settings,solve)
        else:
            report=solve(args.input,args.output,settings)
            print(f"{report['installed_parts']}/{report['requested_parts']}: {report['status']} ({report['termination']})")


if __name__=='__main__': main()
