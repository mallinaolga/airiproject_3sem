"""Progressive assembly views. Dashed solids are annotations, never components.

Verified linear paths and unverified connection schematics are explicitly separated.
The exporter does not change the accepted geometry or its verification status.
"""
from pathlib import Path
import numpy as np
import cadquery as cq

from assembly.design.assembly_geometry import GeometryRejected
from assembly.design.assembly_planning import find_sequence


def schematic_sequence(parts, raw, joints):
    """Connected graph order for illustration only, not an installation plan."""
    base = next(iter(raw))
    installed = [base]
    sequence = [dict(component=base, action="place_base", stationary_components=[])]
    while len(installed) < len(raw):
        for joint in joints:
            a, b = joint.owners
            if (a in installed) == (b in installed):
                continue
            moving = b if a in installed else a
            sign = 1 if moving == a else -1
            direction = sign * (joint.directions[0] if joint.directions else joint.axis)
            travel = 1.2 * (parts[moving].BoundingBox().DiagonalLength +
                            cq.Compound.makeCompound([parts[n] for n in installed]).BoundingBox().DiagonalLength)
            sequence.append(dict(component=moving, action="connection_schematic",
                stationary_components=list(installed), start_translation=(direction*travel).tolist(),
                final_translation=[0, 0, 0], joint=joint.id))
            installed.append(moving)
            break
        else:
            raise GeometryRejected("Cannot illustrate disconnected assembly graph")
    for joint in joints:
        for name, _ in joint.hardware:
            direction = joint.axis if "bolt" in name or "screw" in name else -joint.axis
            travel = 1.2 * sum(parts[n].BoundingBox().DiagonalLength for n in joint.owners)
            sequence.append(dict(component=name, action="connection_schematic",
                stationary_components=list(installed), start_translation=(direction*travel).tolist(),
                final_translation=[0, 0, 0], joint=joint.id))
            installed.append(name)
    return sequence


def dashed_line(start, end, radius, segments=24):
    start, end = np.asarray(start, float), np.asarray(end, float)
    delta = end-start
    length = np.linalg.norm(delta)
    if length <= 1e-9:
        return []
    direction = delta/length
    return [cq.Solid.makeCylinder(radius, length/segments*.55,
                cq.Vector(*(start+delta*i/segments)), cq.Vector(*direction))
            for i in range(segments)]


def motion_annotation(joint, moving, anchor, offset):
    """World-space path of an off-axis reference point, with explicit assumptions.

    Helices denote nominal screw motion, not simulated threads. Approach is
    straight; rotation starts only over engagement, not over the full view gap.
    """
    p = joint.parameters
    kind = p.get("joint_type", p.get("type"))
    hardware = next((n for n, _ in joint.hardware if n == moving), None)
    screw = kind == "threaded" or hardware and ("nut" in hardware or "screw" in hardware)
    bayonet = kind == "bayonet" and moving in joint.owners
    if not screw and not bayonet:
        return [np.array([anchor+offset, anchor])], dict(
            motion_kind="linear", joint=joint.id, start_rotation_degrees=0.)
    rotation = np.asarray(p["cut_to_world_rotation"], float)
    axis, u, v = rotation[:, 2], rotation[:, 0], rotation[:, 1]
    sign = 1. if np.dot(offset, axis) >= 0 else -1.
    if bayonet:
        spec = p["spec"]
        display_radius = spec["radius"]+spec["lug_projection"]
        turn = float(p["turn_angle_degrees"])
        angles = np.linspace(-sign*np.deg2rad(turn), 0., 41)
        curve = np.array([anchor+display_radius*(np.cos(a)*u+np.sin(a)*v) for a in angles])
        return [np.array([curve[0]+offset, curve[0]]), curve], dict(
            motion_kind="axial_then_rotation", joint=joint.id, axis_world=axis.tolist(),
            rotation_origin_world=anchor.tolist(), start_rotation_degrees=-sign*turn,
            turn_degrees=sign*turn, radius_mm=display_radius, motion_verified=False)
    diameter = p.get("nominal_diameter", 6.)
    engagement = p.get("engagement_length", diameter)
    if hardware:
        specs = p.get("bolts", [p])
        index = int(hardware.rsplit("_", 1)[-1])-1 if hardware.rsplit("_", 1)[-1].isdigit() else 0
        spec = specs[min(index, len(specs)-1)]
        diameter = spec.get("shaft_diameter", diameter)
        engagement = spec.get("nut", {}).get("height", diameter)
        # Use this bolt's actual axis, including multi-bolt groups.
        anchor = np.asarray(p["cut_origin"])+rotation@np.asarray(spec.get("center_in_cut_frame", [0, 0, 0]))
    depth = min(float(engagement), float(np.linalg.norm(offset)))
    nominal_pitch = p.get("nominal_pitch")
    pitch = float(nominal_pitch) if nominal_pitch else depth/3.
    turns = depth/pitch
    display_radius = float(diameter)/2.*1.2
    t = np.linspace(0., 1., min(801, max(65, int(turns*32)+1)))
    curve = np.array([anchor+sign*axis*depth*(1-s)+display_radius*(
        np.cos(sign*2*np.pi*turns*(1-s))*u+np.sin(sign*2*np.pi*turns*(1-s))*v) for s in t])
    start = curve[0]-sign*axis*depth+offset
    return [np.array([start, curve[0]]), curve], dict(
        motion_kind="helical", joint=joint.id, axis_world=axis.tolist(),
        rotation_origin_world=anchor.tolist(), start_rotation_degrees=sign*360*turns,
        turn_degrees=-sign*360*turns, engagement_mm=depth, radius_mm=display_radius,
        pitch_mm=pitch, pitch_assumed=nominal_pitch is None, turns=turns,
        handedness="right", handedness_assumed=True, motion_verified=False,
        note="Symbolic screw motion; no modeled thread or global helical collision validation")


def dashed_curves(curves, radius):
    shapes = []
    for points in curves:
        if len(points) == 2:
            shapes.extend(dashed_line(points[0], points[1], radius))
        else:
            for a, b in zip(points[:-1:2], points[1::2]):
                delta = b-a
                if np.linalg.norm(delta) > 1e-9:
                    shapes.append(cq.Solid.makeCylinder(radius, np.linalg.norm(delta),
                        cq.Vector(*a), cq.Vector(*(delta/np.linalg.norm(delta)))))
    return shapes


def rotation_arrow(motion, offset, model_size):
    """Large direction glyph in the open approach gap, NOT a physical trajectory."""
    axis = np.asarray(motion["axis_world"], float)
    center = np.asarray(motion["rotation_origin_world"])+offset*.5
    basis = np.eye(3)[np.argmin(np.abs(axis))]
    u = np.cross(axis, basis); u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    radius = min(max(model_size*.13, 8*motion["radius_mm"]), np.linalg.norm(offset)*.23)
    thickness = radius*.035
    angle = motion["turn_degrees"]
    sweep = np.sign(angle)*(300. if motion["motion_kind"] == "helical" else abs(angle))
    angles = np.linspace(0., np.deg2rad(sweep), max(13, int(abs(sweep)/6)+1))
    points = np.array([center+radius*(np.cos(a)*u+np.sin(a)*v) for a in angles])
    shapes = []
    for a, b in zip(points[:-1], points[1:]):
        delta = b-a
        shapes.append(cq.Solid.makeCylinder(thickness, np.linalg.norm(delta), cq.Vector(*a),
                                            cq.Vector(*(delta/np.linalg.norm(delta)))))
    tangent = np.sign(sweep)*(-np.sin(angles[-1])*u+np.cos(angles[-1])*v)
    shapes.append(cq.Solid.makeCone(thickness*3.5, 0., thickness*9.,
                                   cq.Vector(*points[-1]), cq.Vector(*tangent)))
    return shapes, dict(center_world=center.tolist(), radius_mm=radius,
                        sweep_degrees=float(sweep), symbolic_direction_only=True)


def export_trajectories(state, parts, names, target, geometry, max_states=256):
    from assembly.design.assembly_generator import save_json
    target = Path(target)
    target.mkdir(parents=True, exist_ok=False)
    report = dict(status="planning", units="mm", coordinate_frame="source_world",
                  continuous_path_proven=False, annotations_are_components=False, steps=[])
    save_json(target/"trajectories.json", report)
    try:
        reason = None
        try:
            sequence, planning = find_sequence(parts, state.raw, state.joints, geometry, max_states)
            if any(s["action"] not in ("place_base", "linear_insertion") for s in sequence):
                raise GeometryRejected("Rotational, deforming or symbolic-thread motion is not a verified linear trajectory")
            for step in sequence[1:]:
                if step["component"] in state.raw and not any(
                        step["component"] in j.owners and any(
                            n in step["stationary_components"] for n in j.owners)
                        for j in state.joints):
                    raise GeometryRejected("Found motion order contains disconnected intermediate subassemblies")
            status = "sampled_clear"
        except (ValueError, RuntimeError) as error:
            reason = str(error)
            sequence = schematic_sequence(parts, state.raw, state.joints)
            planning = None
            status = "schematic_unverified"
        report.update(status=status, reason=reason, planning=planning,
                      base_component=names[sequence[0]["component"]],
                      note=("Dashed line: sampled linear installation; continuous clearance is not proven."
                            if status == "sampled_clear" else
                            "SCHEMATIC ONLY: dashed line links separated and final poses; it is NOT a verified motion. "
                            "Rotation/deformation and obstruction by other parts may be required."))
        radius = max(.03, state.original.BoundingBox().DiagonalLength*.0015)
        for number, step in enumerate(sequence[1:], 1):
            moving = step["component"]
            stationary = step["stationary_components"]
            offset = np.asarray(step["start_translation"], float)
            view = cq.Assembly(name=f"{status}_step_{number:03d}")
            solids = []
            for name in stationary:
                view.add(parts[name], name=names[name], color=cq.Color(.3, .55, .8))
                solids.append(parts[name])
            links = [j for j in state.joints if
                     (moving in j.owners and any(n in stationary for n in j.owners if n != moving))
                     or any(n == moving for n, _ in j.hardware)]
            anchor = np.array(parts[moving].Center().toTuple())
            if links:
                p = links[0].parameters
                anchor = (np.asarray(p["cut_origin"]) + np.asarray(p["cut_to_world_rotation"]) @
                          np.asarray(p.get("center_in_cut_frame", [0, 0, 0])))
            # Show every engaged interface, not just whichever joint is listed first.
            motions, dashes = [], []
            for link in links:
                p = link.parameters
                point = np.asarray(p["cut_origin"])+np.asarray(p["cut_to_world_rotation"])@np.asarray(
                    p.get("center_in_cut_frame", [0, 0, 0]))
                curves, motion = motion_annotation(link, moving, point, offset)
                motion["path_points_world"] = [c.tolist() for c in curves]
                motions.append(motion)
                dashes.extend(dashed_curves(curves, min(radius, motion.get("radius_mm", radius*12)/12)))
            if not links:
                dashes = dashed_line(anchor+offset, anchor, radius)
                motions = [dict(motion_kind="linear", start_rotation_degrees=0.)]
            nonlinear = [m for m in motions if m["motion_kind"] != "linear"]
            arrows = []
            for motion in nonlinear:
                glyph, info = rotation_arrow(motion, offset, state.original.BoundingBox().DiagonalLength)
                arrows.extend(glyph)
                motion["rotation_arrow"] = info
            step_status = "schematic_unverified" if nonlinear else status
            separated = parts[moving]
            if nonlinear:
                m = nonlinear[0]
                origin = np.array(m["rotation_origin_world"])
                separated = separated.rotate(tuple(origin), tuple(origin+np.array(m["axis_world"])),
                                              m["start_rotation_degrees"])
                report.update(status="schematic_unverified",
                    note="Motion-type illustrations include symbolic screw/rotation paths; global installation is unverified.")
            separated = separated.translate(tuple(offset))
            view.add(separated, name=names[moving]+"_moving", color=cq.Color(1., .55, .1))
            solids.append(separated)
            view.add(cq.Compound.makeCompound(dashes), name="ANNOTATION_dashed_path",
                     color=cq.Color(.9, .1, .15))
            if arrows:
                view.add(cq.Compound.makeCompound(arrows), name="ANNOTATION_rotation_direction",
                         color=cq.Color(.85, .15, .65))
            prefix = "assembly" if step_status == "sampled_clear" else "schematic"
            motion_label = "_".join(dict.fromkeys(m["motion_kind"] for m in motions))
            stem = f"{prefix}_{number:03d}_{len(stationary)}-{len(stationary)+1}_{motion_label}"
            view.save(str(target/(stem+".step")), exportType="STEP")
            cq.exporters.export(cq.Compound.makeCompound(solids+dashes+arrows), str(target/(stem+".stl")))
            loaded = cq.importers.importStep(str(target/(stem+".step"))).solids().vals()
            if len(loaded) != len(solids)+len(dashes)+len(arrows) or not all(s.isValid() for s in loaded):
                raise GeometryRejected("Trajectory STEP lost parts or annotations")
            report["steps"].append(dict(step=number, moving_component=names[moving],
                installed_components=[names[n] for n in stationary], status=step_status, motions=motions,
                simultaneous_motions_verified=False if nonlinear else None,
                start_translation=offset.tolist(), final_translation=[0, 0, 0],
                anchor_world=anchor.tolist(), dash_count=len(dashes), arrow_solid_count=len(arrows),
                action=step["action"], checked_positions=step.get("checked_positions"),
                distances=step.get("distances"), step_file=stem+".step", stl_file=stem+".stl"))
            save_json(target/"trajectories.json", report)
        (target/"README.txt").write_text(
            ("Проверены отдельные положения линейного движения; непрерывный путь не доказан.\n"
             if report["status"] == "sampled_clear" else
             "ТОЛЬКО СХЕМА СОЕДИНЕНИЙ. Пунктир не подтверждает допустимый путь движения!\n") +
            report["note"]+"\n\nОткрывайте STEP по порядку номеров. Синий — установленные детали, "
            "оранжевый — следующая деталь, красный пунктир — обозначение пути или схемы связи. "
            "В следующем файле предыдущая деталь уже установлена. "
            "В STL пунктир сохранён объёмными штрихами, цвета не поддерживаются. "
            "Это иллюстрации, а не модели для изготовления.\n",
            encoding="utf-8")
        report["export_complete"] = True
    except Exception as error:
        report.update(status="export_failed", export_complete=False, error=f"{type(error).__name__}: {error}")
    save_json(target/"trajectories.json", report)
    return dict(folder="../trajectories", status=report["status"],
                step_count=len(report["steps"]), export_complete=report.get("export_complete", False))
