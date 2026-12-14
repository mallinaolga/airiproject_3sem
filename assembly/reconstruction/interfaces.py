"""Recognize actual protrusions by B-rep template equality, not metadata or names.

Profiles are fitted in an inferred contact frame. Symbolic threads cannot be
distinguished from smooth pins using geometry; this ambiguity is preserved.
"""
from dataclasses import asdict
import math
import numpy as np
from scipy.spatial.transform import Rotation
from assembly.joints.grooves.generate_grooves import Profile, profile_prism
from assembly.design.assembly_geometry import halfspace, difference_volume, frame, AssemblySettings
from assembly.design.assembly_validation import transform_part
from .features import extract, basis


def _profiles(shape,tolerance):
    bb=shape.BoundingBox(); depth=-bb.zmin
    vertices=np.array([v.Center().toTuple() for v in shape.Vertices()])
    top=vertices[np.abs(vertices[:,2])<1e-5]
    if len(top)<2 or depth<=1e-5: return []
    width=float(np.ptp(top[:,0])); bottom=vertices[np.abs(vertices[:,2]-bb.zmin)<1e-5]
    # A V wedge is triangular: test its closed 3-vertex section explicitly
    # before the rectangular and variable-width families. Deriving it from
    # just the two outer X extrema had previously let the generic fallback
    # misclassify/take the wrong template on imported STEP edge orderings.
    options=[Profile('v',width,depth),Profile('rectangular',width,depth)]
    if len(bottom)>1:
        bw=float(np.ptp(bottom[:,0]))
        if bw>0 and abs(bw-width)>1e-5:
            kind='dovetail' if bw>width else 'trapezoid'
            options.append(Profile(kind,width,depth,bottom_width=bw))
            if bw>width:
                for z in sorted(set(np.round(vertices[:,2],8))):
                    if -depth+1e-5<z<-1e-5:
                        options.append(Profile('t',width,depth,bottom_width=bw,neck_depth=-float(z)))
    if abs(width-2*depth)<1e-5: options.append(Profile('round',width,depth,radius=depth))
    matches=[]
    for spec in options:
        try:
            model=profile_prism(spec,bb.ylen)
            delta=difference_volume(shape,model)
            if delta<=tolerance: matches.append((delta,spec))
        except ValueError: continue
    if not matches:return []
    matches.sort(key=lambda item:(item[0],item[1].kind))
    return [dict(kind='groove',profile=asdict(matches[0][1]),
                 recognition_error_volume=matches[0][0])]


def _snap(shape,tolerance):
    from assembly.joints.snap_fit import SnapFitSpec, tongue_shape
    bb=shape.BoundingBox()
    vertices=np.array([v.Center().toTuple() for v in shape.Vertices()])
    top=vertices[np.abs(vertices[:,2])<1e-5]
    if len(top)<2: return None
    thickness=float(np.ptp(top[:,0])); hook=bb.xmax-thickness/2
    shoulder=vertices[np.abs(vertices[:,0]-bb.xmax)<1e-5]
    if thickness<=0 or hook<=1e-5 or len(shoulder)==0: return None
    length=-bb.zmin; ramp=length+float(np.min(shoulder[:,2]))
    if ramp<=0: return None
    spec=SnapFitSpec(length,thickness,bb.ylen,hook,math.degrees(math.atan2(hook,ramp)),
                     max_deflection=.2*length,relief_depth=.2*length)
    if difference_volume(shape,tongue_shape(spec))<=tolerance:
        return dict(kind='snap_fit',spec=asdict(spec),material_properties_inferred=False,
                    deflection_limit_assumed=True)
    return None


def _bayonet(shape,receiver,settings):
    from assembly.joints.bayonet import BayonetSpec, _tools
    fs=[f for f in extract(shape) if f.kind=='cylinder' and f.role=='outer']
    if len(fs)<3: return None
    stem=min(fs,key=lambda f:f.radius); lug=max(fs,key=lambda f:f.radius)
    if lug.radius-stem.radius<1e-4 or lug.angle>math.pi: return None
    inner=[f for f in extract(receiver) if f.kind=='cylinder' and f.role=='inner' and
        np.linalg.norm(np.cross(f.axis,stem.axis))<1e-6 and
        np.linalg.norm(np.cross(f.origin-stem.origin,stem.axis))<1e-5]
    for track in inner:
        gap=track.radius-lug.radius
        if not -settings.distance_tolerance<=gap<=settings.max_radial_clearance: continue
        gap=max(0.,gap)
        turn=math.degrees(track.angle-lug.angle-2*math.asin(gap/lug.radius))
        if not 1<turn<170: continue
        try:
            spec=BayonetSpec(stem.radius,-shape.BoundingBox().zmin,lug.radius-stem.radius,
                            lug.length,math.degrees(lug.angle),turn)
            geometry=AssemblySettings(clearance=gap,min_wall=.1)
            expected,_,_,_=_tools(spec,geometry)
            # A cylinder face centroid is radial for an arc, unlike a full tube.
            p=np.array(lug.face.Center().toTuple()); angle=math.degrees(math.atan2(p[1],p[0]))-turn
            rz=Rotation.from_euler('z',angle,degrees=True).as_matrix()
            normalized=transform_part(shape,rz.T,np.zeros(3))
            if difference_volume(normalized,expected)<=settings.volume_tolerance:
                return dict(kind='bayonet',spec=asdict(spec),clearance=gap),rz
        except (ValueError,RuntimeError): continue
    return None


def bayonet_roots(features, tolerance=1e-5):
    """Find possible boss roots from two opposite short coaxial lug arcs.

    This is only a cheap proposal filter. describe_interface still requires
    exact protrusion-template equality and a compatible receiver channel.
    """
    arcs=[f for f in features if f.kind=='cylinder' and f.role=='outer'
          and .1<f.angle<math.pi and f.arc_mid is not None]
    roots=[]
    for patch in features:
        if patch.kind!='plane': continue
        for opening in patch.openings:
            if opening.get('role')!='tongue': continue
            origin=opening['origin']
            aligned=[]
            for f in arcs:
                if (abs(np.dot(f.axis,patch.axis))<1-1e-7 or
                    np.linalg.norm(np.cross(f.origin-origin,patch.axis))>=tolerance):
                    continue
                start=float(np.dot(f.origin-origin,-patch.axis))
                end=start+float(np.dot(f.axis,-patch.axis))*f.length
                # Lugs lie beyond the shoulder, opposite the donor material.
                # Their own end faces must not be mistaken for boss roots.
                if max(start,end)<-tolerance: aligned.append(f)
            for i,first in enumerate(aligned):
                for second in aligned[i+1:]:
                    if (abs(first.radius-second.radius)>tolerance or
                        abs(first.length-second.length)>tolerance or
                        abs(np.dot(first.origin-second.origin,patch.axis))>tolerance or
                        np.dot(first.arc_mid,second.arc_mid)>-.99):
                        continue
                    if not any(np.linalg.norm(origin-r['origin'])<tolerance and
                               np.dot(-patch.axis,r['axis'])>1-1e-7 for r in roots):
                        position=float(np.dot(first.origin-origin,-patch.axis))
                        endpoint=position+float(np.dot(first.axis,-patch.axis))*first.length
                        roots.append(dict(origin=origin,axis=-patch.axis,tangent=first.arc_mid,
                            lug_radius=first.radius,lug_angle=first.angle,
                            lug_interval=sorted((position,endpoint))))
                    break
                else: continue
                break
    return roots


def describe_bayonets(fixed,moving,roots_fixed,roots_moving,rotation,shift,settings,budget,
                     features_fixed=(),features_moving=()):
    """Recognize rotational interfaces even for a cylinder-derived pose.

    Restricting recognition to planar candidates let coaxial bayonet fits
    bypass the rotation/retention check and be installed at the entry angle.
    """
    descriptions=[]
    for donor,roots in [('fixed',roots_fixed),('moving',roots_moving)]:
        for root in roots:
            budget.check()
            if donor=='moving':
                origin=rotation@root['origin']+shift
                normal=rotation@root['axis']; tangent=rotation@root['tangent']
            else:
                origin=root['origin']; normal=-root['axis']; tangent=root['tangent']
            axis=normal if donor=='moving' else -normal
            receiver_features=features_fixed if donor=='moving' else features_moving
            has_channel=False
            for f in receiver_features:
                if f.kind!='cylinder' or f.role!='inner' or f.angle<root['lug_angle']+.08: continue
                gap=f.radius-root['lug_radius']
                if not -settings.distance_tolerance<=gap<=settings.max_radial_clearance: continue
                direction=f.axis if donor=='moving' else rotation@f.axis
                center=f.origin if donor=='moving' else rotation@f.origin+shift
                if (np.linalg.norm(np.cross(direction,axis))>1e-6 or
                    np.linalg.norm(np.cross(center-origin,axis))>settings.distance_tolerance): continue
                start=float(np.dot(center-origin,axis)); end=start+float(np.dot(direction,axis))*f.length
                low,high=root['lug_interval']
                if min(max(start,end),high)-max(min(start,end),low)>=.8*(high-low):
                    has_channel=True; break
            if not has_channel: continue
            found=describe_interface(fixed,moving,normal,origin,settings,budget,tangent=tangent,expected_kind='bayonet')
            descriptions.extend(d for d in found if d['kind']=='bayonet')
    return descriptions


def describe_interface(fixed,moving,normal,origin,settings,budget,tangent=None,expected_kind=None):
    descriptions=[]
    # Either the moving or the fixed component can carry an integral protrusion.
    for donor_name,donor,receiver,axis in [('moving',moving,fixed,normal),('fixed',fixed,moving,-normal)]:
        # A world-axis-derived frame changes roll when a STEP part is rotated.
        # Use the measured profile wall/edge direction whenever available.
        budget.check(); rotation=frame(axis) if tangent is None else basis(tangent,axis)
        local=transform_part(donor,rotation.T,-rotation.T@origin)
        protrusion=local.intersect(halfspace(local,False)).clean()
        if not protrusion.Solids() or protrusion.Volume()>.45*donor.Volume(): continue
        if protrusion.BoundingBox().zmax < -1e-5: continue
        for component in protrusion.Solids()[:8]:
            budget.check()
            if component.distance(transform_part(receiver,rotation.T,-rotation.T@origin))>settings.max_radial_clearance+1e-5: continue
            for spin in ((0,) if expected_kind=='bayonet' else (0,90,180,270)):
                budget.check()
                rz=Rotation.from_euler('z',spin,degrees=True).as_matrix(); r=rotation@rz
                # Match this component rather than an unrelated second protrusion.
                target=transform_part(component,rz.T,np.zeros(3)); bb=target.BoundingBox()
                top=[v.Center().toTuple() for v in target.Vertices() if abs(v.Center().z)<1e-5]
                cx=(bb.xmin+bb.xmax)/2; cy=(bb.ymin+bb.ymax)/2
                centers=[np.array([cx,cy,0.])]
                if top:
                    xs=[p[0] for p in top]; centers.append(np.array([(min(xs)+max(xs))/2,cy,0.]))
                for center in centers:
                    normalized=target.translate(tuple(-center)); world_origin=origin+r@center
                    receiver_local=transform_part(receiver,r.T,-r.T@world_origin)
                    # The section/boolean recognizers are heuristic and STEP
                    # B-reps can contain degenerate edges. A malformed
                    # hypothesis must be treated as "profile not recognized",
                    # never as a fatal solver error.
                    recognition_errors=[]
                    try: found=[] if expected_kind=='bayonet' else _profiles(normalized,settings.volume_tolerance)
                    except Exception as error:
                        found=[]; recognition_errors.append('profile:'+type(error).__name__)
                    fitted_r=r
                    # The exact profile B-rep test is conclusive for this
                    # protrusion; avoid snap/bayonet Booleans for already
                    # recognized groove candidates.
                    if not found and expected_kind!='bayonet':
                        try: snap=_snap(normalized,settings.volume_tolerance)
                        except Exception as error:
                            snap=None; recognition_errors.append('snap_fit:'+type(error).__name__)
                        if snap: found=[snap]
                    if not found:
                        try: bayonet=_bayonet(normalized,receiver_local,settings)
                        except Exception as error:
                            bayonet=None; recognition_errors.append('bayonet:'+type(error).__name__)
                        if bayonet:
                            desc,extra=bayonet; found=[desc]; fitted_r=r@extra
                    if not found: continue
                    for desc in found:
                        desc.update(donor=donor_name,rotation=fitted_r.tolist(),origin=world_origin.tolist(),
                            fit='brep_symmetric_difference',clearance=desc.get('clearance',max(0.,normalized.distance(receiver_local))),
                            protrusion_volume=component.Volume())
                        if recognition_errors: desc['recognition_warnings']=recognition_errors
                    descriptions.extend(found); break
                if found: break
    # No semantic guess for an unrecognized primitive; matching still uses geometry.
    return descriptions
