"""Reference-bearing preparation. Nothing here is imported by the solver."""
import json
from pathlib import Path
import cadquery as cq
import numpy as np
from scipy.spatial.transform import Rotation
from assembly.design.assembly_geometry import require_solid
from assembly.design.assembly_validation import transform_part
from assembly.design.geometry_analysis import load_part
from assembly.design.decomposition import union, geometric_split


def save_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)


def load_inputs(folder):
    paths = sorted(Path(folder).glob('*.step'))
    if len(paths)<2:
        raise ValueError('Input directory must contain at least two individual STEP files')
    return {p.stem: require_solid(load_part(p), p.name) for p in paths}


def scatter(parts, seed):
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(parts)); values = list(parts.values())
    scattered, truth, reference = {}, {}, {}
    for i, index in enumerate(order):
        name = f'part_{i:03d}'
        r = Rotation.random(random_state=rng).as_matrix()
        t = rng.uniform(-150, 150, 3)
        shape = require_solid(values[index], name)
        scattered[name] = transform_part(shape, r, t)
        reference[name] = shape
        truth[name] = dict(rotation=r.tolist(), translation=t.tolist(), source_name=list(parts)[index])
    return scattered, reference, truth


def prepare(parts, output, seed=42, original=None, provenance=None):
    if len(parts)<2: raise ValueError('Expected at least two components')
    target = Path(output)
    if target.exists() and any(target.iterdir()): raise FileExistsError(f'Nonempty case: {target}')
    inputs, reference, truth = scatter(parts, seed)
    for folder, shapes in [('input', inputs), ('private/reference_parts', reference)]:
        (target/folder).mkdir(parents=True, exist_ok=True)
        for name, shape in shapes.items(): cq.exporters.export(shape, str(target/folder/(name+'.step')))
    cq.exporters.export(original if original is not None else union(parts.values()), str(target/'original.step'))
    cq.exporters.export(union(reference.values()), str(target/'reference.step'))
    cq.exporters.export(cq.Compound.makeCompound(list(inputs.values())), str(target/'scattered.step'))
    save_json(target/'private/truth.json', truth)
    save_json(target/'preparation.json', dict(seed=seed, count=len(parts), provenance=provenance,
              reference='Actual component geometry, including existing fasteners; original is informational'))
    return target


def from_assembly(folder):
    folder = Path(folder)
    meta = json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    return {c['name']: transform_part(load_part(folder/c['step']), np.array(c['rotation_matrix']),
            np.array(c['translation'])) for c in meta['components']}


def generated_parts(seed):
    """Compatibility preparation now uses the standard decomposition and joints."""
    from assembly.design.assembly_source import generate_source, decomposition_history
    from assembly.design.decomposition import decompose, DecompositionSettings
    from assembly.joints.joint_design import materialize
    from assembly.design.assembly_geometry import AssemblySettings
    original,parameters,program=generate_source(seed,complexity='decomposition')
    geometry=AssemblySettings()
    state=decompose(original,seed,geometry,DecompositionSettings(),history=decomposition_history(parameters))
    if not state.assembly.get('success'): raise ValueError(state.assembly.get('reason','Joint generation failed'))
    return materialize(state.raw,state.joints,geometry),original,parameters,program
