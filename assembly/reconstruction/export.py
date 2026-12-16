"""Export the selected search branch, not rejected branches, as separate stages."""
from pathlib import Path
import json
import cadquery as cq
import numpy as np
from assembly.design.assembly_validation import transform_part
from .preparation import save_json


def placed_shapes(parts, solution):
    return {n: transform_part(parts[n], np.array(p['rotation']), np.array(p['translation']))
            for n,p in solution['placements'].items()}


def export_result(parts, report, output):
    target = Path(output); target.mkdir(parents=True, exist_ok=True)
    save_json(target/'search.json', report)
    shapes = placed_shapes(parts, report['solution']); order = report['solution']['order']
    palette = [(0.25,.55,.95),(.95,.55,.2),(.3,.8,.4),(.8,.3,.7),(.8,.8,.2)]
    for i in range(len(order)):
        assembly = cq.Assembly()
        for k,name in enumerate(order[:i+1]):
            assembly.add(shapes[name], name=name, color=cq.Color(*palette[k%len(palette)]))
        assembly.save(str(target/f'step_{i:03d}.step'))
    compound = cq.Compound.makeCompound(list(shapes.values()))
    assembly.save(str(target/'final.step'))
    cq.exporters.export(compound, str(target/'final.stl'))
    # These are ranked search alternatives, never selected using the reference.
    for index,solution in enumerate(report.get('solutions',[])):
        if solution==report['solution']: continue
        folder=target/'alternatives'; folder.mkdir(exist_ok=True)
        alternative=cq.Assembly()
        for k,(name,shape) in enumerate(placed_shapes(parts,solution).items()):
            alternative.add(shape,name=name,color=cq.Color(*palette[k%len(palette)]))
        alternative.save(str(folder/f'solution_{index:03d}.step'))
    export_paths(shapes,report,target,palette)
    export_pair_views(shapes,report,target,palette)
    export_stl_views(parts,report,target)


def export_paths(shapes,report,target,palette):
    from assembly.design.assembly_trajectories import dashed_curves
    folder=target/'trajectories'; folder.mkdir(exist_ok=True)
    installed=[report['solution']['order'][0]]
    records=[]
    for index,edge in enumerate(report['solution']['connections'],1):
        moving=edge['moving']; path=edge['evidence'].get('path')
        if not path or not path.get('poses'):
            records.append(dict(step=index,moving=moving,stationary=list(installed),
                                status='no_exportable_path',reason='No sampled poses in search evidence'))
            installed.append(moving); continue
        view=cq.Assembly()
        for k,name in enumerate(installed): view.add(shapes[name],name=name,color=cq.Color(*palette[k%len(palette)]))
        first=path['poses'][0]
        view.add(transform_part(shapes[moving],np.array(first['rotation']),np.array(first['translation'])),
                 name=moving,color=cq.Color(*palette[index%len(palette)]))
        anchor=np.array(shapes[moving].Center().toTuple()); size=shapes[moving].BoundingBox().DiagonalLength
        if path['kind']=='axial_then_rotation':
            # An off-axis material marker makes real rotational motion visible.
            from assembly.design.assembly_geometry import frame
            anchor+=frame(np.array(edge['evidence'].get('axis',[0,0,1])))[:,0]*size*.2
        points=np.array([np.array(p['rotation'])@anchor+np.array(p['translation']) for p in path['poses']])
        for k,stroke in enumerate(dashed_curves([points],max(.02,size*.0015))):
            view.add(stroke,name=f'path_{k}',color=cq.Color(1.,.15,.1))
        # A small cone at the seated endpoint makes the direction unambiguous
        # in STEP viewers, which often display dashed curves without line ends.
        direction=points[-1]-points[-2] if len(points)>1 else np.zeros(3)
        direction_length=float(np.linalg.norm(direction))
        arrowhead=None
        if direction_length>1e-9:
            direction/=direction_length
            head_length=max(.12,size*.035)
            head_radius=max(.06,size*.012)
            tip=points[-1]
            arrowhead=cq.Solid.makeCone(head_radius,0.,head_length,
                cq.Vector(*(tip-direction*head_length)),cq.Vector(*direction))
            view.add(arrowhead,name='trajectory_direction_arrow',color=cq.Color(1.,.65,.05))
        view.save(str(folder/f'step_{index:03d}.step'))
        record=dict(step=index,moving=moving,stationary=list(installed),status=path.get('status'),
            step_file=f'step_{index:03d}.step',
            path=path,arrow=(dict(start=(points[-1]-direction*head_length).tolist(),end=points[-1].tolist(),
                                  direction=direction.tolist(),length=head_length)
                            if arrowhead is not None else None),
            annotation_only=True,deformed_shape_animation=False,
            direction_convention='arrow points toward the seated/final pose')
        records.append(record)
        save_json(folder/f'step_{index:03d}.json',record)
        installed.append(moving)
    save_json(folder/'index.json',dict(coordinate_frame='assembly_world_mm',
        reference_used_by_search=False,
        note='Each STEP shows already installed components, the moving component at the first pose, a dashed sampled path, and an arrow toward its seated pose.',
        steps=records))


def export_pair_views(shapes,report,target,palette):
    """Export each selected mating pair by itself for direct visual inspection."""
    from assembly.design.assembly_trajectories import dashed_curves
    folder=target/'connections'; folder.mkdir(exist_ok=True)
    records=[]
    for index,edge in enumerate(report['solution']['connections'],1):
        fixed,moving=edge['fixed'],edge['moving']
        evidence=edge['evidence']; path=evidence.get('path') or {}
        stem=f'connection_{index:03d}_{fixed}_{moving}'
        pair=cq.Assembly(name=stem)
        pair.add(shapes[fixed],name=fixed,color=cq.Color(.25,.55,.95))
        pair.add(shapes[moving],name=moving,color=cq.Color(.95,.55,.2))
        pair.save(str(folder/f'{stem}_connected.step'))

        approach_file=None; arrow=None
        poses=path.get('poses') or []
        if poses:
            approach=cq.Assembly(name=f'{stem}_approach')
            approach.add(shapes[fixed],name=fixed,color=cq.Color(.25,.55,.95))
            first=poses[0]
            approach.add(transform_part(shapes[moving],np.asarray(first['rotation']),np.asarray(first['translation'])),
                         name=f'{moving}_incoming',color=cq.Color(.95,.55,.2))
            anchor=np.asarray(shapes[moving].Center().toTuple())
            size=shapes[moving].BoundingBox().DiagonalLength
            if path.get('kind')=='axial_then_rotation':
                from assembly.design.assembly_geometry import frame
                anchor+=frame(np.asarray(evidence.get('axis',[0,0,1])))[:,0]*size*.2
            points=np.asarray([np.asarray(p['rotation'])@anchor+np.asarray(p['translation']) for p in poses])
            for dash_index,stroke in enumerate(dashed_curves([points],max(.02,size*.0015))):
                approach.add(stroke,name=f'path_{dash_index}',color=cq.Color(1.,.15,.1))
            direction=points[-1]-points[-2] if len(points)>1 else np.zeros(3)
            length=float(np.linalg.norm(direction))
            if length>1e-9:
                direction/=length; head_length=max(.12,size*.035); head_radius=max(.06,size*.012)
                approach.add(cq.Solid.makeCone(head_radius,0.,head_length,
                    cq.Vector(*(points[-1]-direction*head_length)),cq.Vector(*direction)),
                    name='direction_to_seated_pose',color=cq.Color(1.,.65,.05))
                arrow=dict(start=(points[-1]-direction*head_length).tolist(),end=points[-1].tolist(),
                           direction=direction.tolist())
            approach.save(str(folder/f'{stem}_approach.step'))
            approach_file=f'{stem}_approach.step'
        recognized=evidence.get('recognition',[])
        records.append(dict(step=index,fixed=fixed,moving=moving,
            connected_step=f'{stem}_connected.step',approach_step=approach_file,
            evidence_type=evidence.get('type'),recognized_interfaces=recognized,
            recognized_profile=any(x.get('kind')=='groove' for x in recognized),
            path_kind=path.get('kind'),path_status=path.get('status'),
            arrow_toward_seated_pose=arrow,
            note=('A recognized groove profile is present.' if any(x.get('kind')=='groove' for x in recognized)
                  else 'This is only the solver-selected geometric contact; no groove profile was recognized.')))
    save_json(folder/'index.json',dict(steps=records,
        note='Connected STEP files show only the two mating components. Approach STEP files show the moving part separated, with a dashed path and arrow to its seated pose. Check recognized_profile before treating a contact as a groove joint.'))


def _path_mesh_annotations(shape,path,evidence):
    from assembly.design.assembly_trajectories import dashed_curves
    poses=path.get('poses') or []
    if not poses:return []
    size=shape.BoundingBox().DiagonalLength
    anchor=np.asarray(shape.Center().toTuple())
    if path.get('kind')=='axial_then_rotation':
        from assembly.design.assembly_geometry import frame
        anchor+=frame(np.asarray(evidence.get('axis',[0,0,1])))[:,0]*size*.2
    points=np.asarray([np.asarray(p['rotation'])@anchor+np.asarray(p['translation']) for p in poses])
    annotations=list(dashed_curves([points],max(.02,size*.0015)))
    direction=points[-1]-points[-2] if len(points)>1 else np.zeros(3)
    length=float(np.linalg.norm(direction))
    if length>1e-9:
        direction/=length; head_length=max(.12,size*.035); head_radius=max(.06,size*.012)
        annotations.append(cq.Solid.makeCone(head_radius,0.,head_length,
            cq.Vector(*(points[-1]-direction*head_length)),cq.Vector(*direction)))
    return annotations


def export_stl_views(parts,report,output):
    """Write mesh versions of cumulative stages, pairs and approach views."""
    target=Path(output); shapes=placed_shapes(parts,report['solution'])
    order=report['solution']['order']; written=[]
    components=target/'components'; components.mkdir(exist_ok=True)
    component_index=[]
    for name,shape in parts.items():
        input_name=f'{name}_input.stl'; placed_name=f'{name}_assembled.stl'
        cq.exporters.export(shape,str(components/input_name))
        if name in shapes:
            cq.exporters.export(shapes[name],str(components/placed_name))
        else:
            placed_name=None
        component_index.append(dict(component=name,input_stl=input_name,assembled_stl=placed_name,
                                    installed=name in shapes))
        written.append(str(components/input_name))
        if placed_name: written.append(str(components/placed_name))
    save_json(components/'index.json',dict(parts=component_index,
        note='input STL is the anonymous input geometry; assembled STL uses the solver placement when installed.'))
    for index in range(len(order)):
        filename=f'step_{index:03d}.stl'
        cq.exporters.export(cq.Compound.makeCompound([shapes[n] for n in order[:index+1]]),
                            str(target/filename))
        written.append(str(target/filename))
    cq.exporters.export(cq.Compound.makeCompound(list(shapes.values())),str(target/'final.stl'))
    written.append(str(target/'final.stl'))

    connections=target/'connections'; connections.mkdir(exist_ok=True)
    trajectories=target/'trajectories'; trajectories.mkdir(exist_ok=True)
    connection_records=[]; trajectory_records=[]; installed=[order[0]]
    for index,edge in enumerate(report['solution']['connections'],1):
        fixed,moving=edge['fixed'],edge['moving']; evidence=edge['evidence']
        path=evidence.get('path') or {}; stem=f'connection_{index:03d}_{fixed}_{moving}'
        connected_name=f'{stem}_connected.stl'
        cq.exporters.export(cq.Compound.makeCompound([shapes[fixed],shapes[moving]]),
                            str(connections/connected_name))
        approach_name=None; trajectory_name=None
        poses=path.get('poses') or []
        if poses:
            first=poses[0]
            incoming=transform_part(shapes[moving],np.asarray(first['rotation']),np.asarray(first['translation']))
            annotations=_path_mesh_annotations(shapes[moving],path,evidence)
            pair_objects=[shapes[fixed],incoming,*annotations]
            approach_name=f'{stem}_approach.stl'
            cq.exporters.export(cq.Compound.makeCompound(pair_objects),str(connections/approach_name))
            trajectory_name=f'step_{index:03d}.stl'
            cq.exporters.export(cq.Compound.makeCompound([*(shapes[n] for n in installed),incoming,*annotations]),
                                str(trajectories/trajectory_name))
            written.extend([str(connections/approach_name),str(trajectories/trajectory_name)])
        connection_records.append(dict(step=index,fixed=fixed,moving=moving,
            connected_stl=connected_name,approach_stl=approach_name))
        trajectory_records.append(dict(step=index,moving=moving,stationary=list(installed),
            stl_file=trajectory_name,path_status=path.get('status')))
        installed.append(moving)
        written.append(str(connections/connected_name))

    connection_index=connections/'index.json'
    if connection_index.exists():
        data=json.loads(connection_index.read_text(encoding='utf-8'))
        by_step={row['step']:row for row in connection_records}
        for row in data.get('steps',[]): row.update(by_step.get(row['step'],{}))
        save_json(connection_index,data)
    trajectory_index=trajectories/'index.json'
    if trajectory_index.exists():
        data=json.loads(trajectory_index.read_text(encoding='utf-8'))
        by_step={row['step']:row for row in trajectory_records}
        for row in data.get('steps',[]): row.update(by_step.get(row['step'],{}))
        save_json(trajectory_index,data)
    return dict(stl_files=written,stage_count=len(order),connection_count=len(connection_records))
