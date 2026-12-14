"""Reproducible successes AND negative cases; no filtering by solver outcome."""
from dataclasses import replace
from pathlib import Path
import json
import cadquery as cq
from .preparation import prepare, generated_parts, save_json


def chain(count):
    parts={}
    for i in range(count):
        w=34-5*i; d=26-3*i
        lower=cq.Workplane('XY').box(w,d,7,centered=(True,True,False)).translate((0,0,i*16))
        upper=cq.Workplane('XY').box(w-5,d-3,9,centered=(True,True,False)).translate((0,0,i*16+7))
        parts[str(i)]=lower.union(upper).val()
    return parts


def pin_hole(clearance=0.):
    plate=cq.Workplane('XY').box(24,18,8,centered=(True,True,False)).cut(cq.Workplane('XY').circle(3+clearance).extrude(8))
    shaft=cq.Workplane('XY').circle(3).extrude(8)
    flange=cq.Workplane('XY').circle(5).extrude(2).translate((0,0,8))
    return {'plate':plate.val(),'pin':shaft.union(flange).val()}


def specs():
    yield 'two_planes',lambda:chain(2),{}
    yield 'cylinder_exact',lambda:pin_hole(0),{}
    yield 'cylinder_clearance',lambda:pin_hole(.15),{}
    yield 'three_parts',lambda:chain(3),{}
    yield 'four_parts',lambda:chain(4),{}
    yield 'five_parts',lambda:chain(5),{}
    yield 'ambiguous_cubes',lambda:{'a':cq.Workplane('XY').box(10,10,10).val(),'b':cq.Workplane('XY').box(10,10,10).translate((0,0,10)).val()},{}
    yield 'incompatible',lambda:{'a':cq.Workplane('XY').sphere(7).val(),'b':cq.Workplane('XY').sphere(3).translate((20,0,0)).val()},{}
    yield 'partial',lambda:dict(chain(2),sphere=cq.Workplane('XY').sphere(2).translate((40,0,0)).val()),{}
    yield 'state_limit',lambda:chain(3),{'max_states':1}
    yield 'time_limit',lambda:chain(3),{'max_seconds':.000001}
    for seed in (101,102):
        yield f'cadgen_{seed}',lambda seed=seed:generated_parts(seed),{}


def benchmark(output, settings, solve):
    root=Path(output); root.mkdir(parents=True,exist_ok=False); rows=[]
    for index,(name,factory,overrides) in enumerate(specs()):
        target=root/name
        print(f'[{index+1}/13] {name}',flush=True)
        row=dict(name=name,seed=1000+index)
        try:
            value=factory(); original=None; provenance={'kind':'analytic_fixture'}
            if isinstance(value,tuple):
                parts,original,parameters,program=value
                provenance={'kind':'CADGen','source_seed':int(name.split('_')[-1]),'parameters':parameters}
            else: parts=value
            prepare(parts,target,row['seed'],original,provenance)
            if isinstance(value,tuple): (target/'source.py').write_text(program,encoding='utf-8')
            report=solve(target/'input',target/'result',replace(settings,**overrides))
            from .evaluation import evaluate
            from .preparation import load_inputs
            evaluation=evaluate(load_inputs(target/'input'),report,load_inputs(target/'private/reference_parts'),
                truth=json.loads((target/'private/truth.json').read_text()),max_seconds=15)
            save_json(target/'result/evaluation.json',evaluation)
            row.update(status=report['status'],installed=report['installed_parts'],requested=report['requested_parts'],
                termination=report['termination'],states=report['states'],backtracks=report['backtracks'],
                matches_reference=evaluation['matches_reference'],symmetric_difference_volume=evaluation['symmetric_difference_volume'])
        except Exception as error:
            row.update(status='failed',error=f'{type(error).__name__}: {error}')
            save_json(target/'failure.json',row)
        rows.append(row); save_json(root/'summary.json',rows)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    return rows
