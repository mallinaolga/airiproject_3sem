"""Finite pose hypotheses followed by real B-rep mating and collision checks."""
from dataclasses import dataclass
import numpy as np
from .features import basis
from assembly.design.assembly_validation import transform_part, overlap_volume


def angular_overlap(a,b,rotation):
    """Coaxial arcs must occupy the same angular sector, not just the same axis."""
    import math
    if min(a.angle,b.angle)>=2*math.pi-1e-6:
        return min(a.angle,b.angle)
    if a.arc_mid is None or b.arc_mid is None:
        return 0.
    separation=float(np.arccos(np.clip(np.dot(a.arc_mid,rotation@b.arc_mid),-1.,1.)))
    total=0.
    for offset in (-2*math.pi,0.,2*math.pi):
        center=separation+offset
        total+=max(0.,min(a.angle/2,center+b.angle/2)-max(-a.angle/2,center-b.angle/2))
    return min(total,a.angle,b.angle)


def cylinder_compatible(a,b,settings):
    if a.kind!=b.kind or a.kind!='cylinder' or {a.role,b.role}!={'inner','outer'}:
        return False
    # Tiny quarter-round Boolean fillets are not pin/bore interfaces. A
    # supported open round groove covers at least a substantial semicircle.
    if min(a.angle,b.angle)<2.2: return False
    hole,pin=(a,b) if a.role=='inner' else (b,a)
    gap=hole.radius-pin.radius
    return (-settings.distance_tolerance<=gap<=settings.max_radial_clearance and
            gap<=max(settings.distance_tolerance,.15*pin.radius))


@dataclass
class Candidate:
    rotation: np.ndarray
    translation: np.ndarray
    score: float
    evidence: dict


def plane_compatible(a, b, settings):
    if not a.signature or not b.signature or len(a.signature) != len(b.signature): return False
    if abs(a.area-b.area) > settings.face_relative_tolerance*max(a.area, b.area): return False
    return all(x[0] == y[0] and abs(x[1]-y[1]) <= max(settings.distance_tolerance,
               settings.face_relative_tolerance*max(x[1], y[1])) for x,y in zip(a.signature,b.signature))


def boundary_compatible(a,b,settings):
    """Outer contour survives internal holes, tenons and sockets."""
    sa,sb=a.outer_signature,b.outer_signature
    return bool(sa and len(sa)==len(sb) and all(x[0]==y[0] and
        abs(x[1]-y[1])<=max(settings.distance_tolerance,settings.face_relative_tolerance*max(x[1],y[1]))
        for x,y in zip(sa,sb)))


def expanded_plane_compatible(a,b,fa,fb,settings):
    """Recall-oriented proposal filter for planar faces split by joint cuts.

    This only admits a pair to pose generation. Acceptance still requires the
    unchanged exact solid collision and planar overlap checks in pair_candidates.
    """
    if a.kind!="plane" or b.kind!="plane": return False
    pa=[f.area for f in fa if f.kind=="plane"]
    pb=[f.area for f in fb if f.kind=="plane"]
    if not pa or not pb: return False
    ratio=min(a.area,b.area)/max(a.area,b.area)
    # One physical contact can be represented by one large face on one part
    # and several smaller planar patches on the other. The final overlap test
    # still requires >=45% coverage of the proposed pair's larger patch.
    return (ratio>=settings.min_expanded_face_area_ratio and
            a.area>=settings.min_feature_face_fraction*max(pa) and
            b.area>=settings.min_feature_face_fraction*max(pb))


def opening_pairs(fa,fb,settings):
    for a in fa:
        for b in fb:
            for oa in a.openings:
                for ob in b.openings:
                    if oa.get('role')==ob.get('role') and oa.get('role') is not None:
                        continue
                    wa,wb=oa['sizes'][0],ob['sizes'][0]
                    if abs(wa-wb)<=max(2*settings.max_radial_clearance,.08*max(wa,wb)):
                        yield a,b,oa,ob


def pair_priority(fa,fb,settings):
    """Cheap geometry-only ordering before any pair Booleans are run."""
    mouths=list(opening_pairs(fa,fb,settings))
    if mouths:
        return (0,min(abs(oa['sizes'][0]-ob['sizes'][0]) for _,_,oa,ob in mouths))
    cylinders=[abs(a.radius-b.radius) for a in fa for b in fb if cylinder_compatible(a,b,settings)]
    if cylinders: return (1,min(cylinders))
    if any(a.kind==b.kind=='plane' and (plane_compatible(a,b,settings) or boundary_compatible(a,b,settings))
           for a in fa for b in fb): return (2,0.)
    return (3,0.)


def potentially_compatible(fa,fb,settings):
    if next(opening_pairs(fa,fb,settings),None) is not None: return True
    return any((a.kind==b.kind=='plane' and (plane_compatible(a,b,settings) or boundary_compatible(a,b,settings))) or
        expanded_plane_compatible(a,b,fa,fb,settings) or
        cylinder_compatible(a,b,settings) for a in fa for b in fb)


def _face_hypotheses(features_a, features_b, settings):
    # Give constrained cylinder fits priority before potentially numerous planes.
    for a in sorted(features_a,key=lambda f:f.kind!='cylinder'):
        for b in sorted(features_b,key=lambda f:f.kind!='cylinder'):
            if a.kind != b.kind: continue
            if a.kind == "plane":
                exact=plane_compatible(a,b,settings)
                outer=boundary_compatible(a,b,settings)
                if not (exact or outer): continue
                # Even congruent faces can belong to a sliding fit with a
                # free in-plane offset. Try matching observed boundary edges
                # before centering the whole faces, so end stops can determine
                # the insertion depth without source pose data.
                for la,ca,ua in a.anchors[:8]:
                    for lb,cb,vb in b.anchors[:8]:
                        if abs(la-lb)>max(settings.distance_tolerance,.02*max(la,lb)): continue
                        for sign in (-1,1):
                            r=basis(sign*ua,-a.axis)@basis(vb,b.axis).T
                            yield a,b,r,ca-r@cb
                for u in a.tangents:
                    for v in b.tangents:
                        for sign in (-1, 1):
                            r = basis(sign*u, -a.axis)@basis(v, b.axis).T
                            ca,cb=(a.outer_center,b.outer_center) if outer and not exact else (a.origin,b.origin)
                            yield a, b, r, ca-r@cb
            else:
                if not cylinder_compatible(a,b,settings): continue
                hole, pin = (a,b) if a.role == "inner" else (b,a)
                gap = hole.radius-pin.radius
                if not -settings.distance_tolerance <= gap <= settings.max_radial_clearance: continue
                for u in a.tangents:
                    for v in b.tangents:
                        for flip in (-1, 1):
                            for spin in (-1, 1):
                                r = basis(spin*u, flip*a.axis)@basis(v, b.axis).T
                                # Align near or far endpoints and centered axial engagement.
                                b0, b1 = sorted((0., flip*b.length))
                                for shift in dict.fromkeys(( -b0, a.length-b1, (a.length-b1-b0)/2)):
                                    yield a, b, r, a.origin+a.axis*shift-r@b.origin

    # Second pass: propose face-centroid alignments for large, similarly sized
    # planes even when the Boolean joint cut changed their edge signatures.
    # The exact B-rep checks below decide whether a proposal is a real mate.
    loose=[]
    for a in features_a:
        if a.kind!="plane": continue
        for b in features_b:
            if b.kind!="plane" or not expanded_plane_compatible(a,b,features_a,features_b,settings): continue
            if plane_compatible(a,b,settings) or boundary_compatible(a,b,settings): continue
            ratio=min(a.area,b.area)/max(a.area,b.area)
            loose.append((ratio,min(a.area,b.area),a,b))
    loose.sort(key=lambda item:(-item[0],-item[1],item[2].face_id,item[3].face_id))
    for _,_,a,b in loose:
        # A centroid-only fit loses the free offset along long slots and often
        # seats a piece against the wrong end face. Also align matching linear
        # boundary anchors; these translations come from anonymous B-rep edge
        # lengths, centers and directions, never from assembly metadata.
        aa=[x for x in a.anchors if x[0]>settings.distance_tolerance][:8]
        ab=[x for x in b.anchors if x[0]>settings.distance_tolerance][:8]
        for la,ca,ua in aa:
            for lb,cb,vb in ab:
                if abs(la-lb)>max(settings.distance_tolerance,.02*max(la,lb)): continue
                for sign in (-1,1):
                    r=basis(sign*ua,-a.axis)@basis(vb,b.axis).T
                    yield a,b,r,ca-r@cb
        for u in a.tangents:
            for v in b.tangents:
                for sign in (-1,1):
                    r=basis(sign*u,-a.axis)@basis(v,b.axis).T
                    yield a,b,r,a.origin-r@b.origin


def hypotheses(features_a, features_b, settings, *, opening_only=False, skip_openings=False):
    """Opening footprints first, then fair rounds across face pairs.

    Previously the first face's anchors could consume the entire pair budget.
    Missing shoulder footprints locate a socket/tongue even when their host
    faces have unequal areas and centroids displaced by a Boolean slot cut.
    """
    mouths=[] if skip_openings else list(opening_pairs(features_a,features_b,settings))
    mouths.sort(key=lambda p:abs(p[2]['sizes'][0]-p[3]['sizes'][0]))
    for a,b,oa,ob in mouths:
        for u in oa['tangents']:
            for v in ob['tangents']:
                for sign in (-1,1):
                    r=basis(sign*u,-a.axis)@basis(v,b.axis).T
                    yield a,b,r,oa['origin']-r@ob['origin']
    if opening_only:
        return

    streams=[]
    for a in features_a:
        for b in features_b:
            if a.kind!=b.kind: continue
            if a.kind=='plane':
                exact=plane_compatible(a,b,settings) or boundary_compatible(a,b,settings)
                if not exact and not expanded_plane_compatible(a,b,features_a,features_b,settings):
                    continue
                priority=(2 if exact else 3,-min(a.area,b.area))
            else:
                if {a.role,b.role}!={'inner','outer'}: continue
                priority=(0 if min(a.angle,b.angle)>6.28318 else 1,abs(a.radius-b.radius))
            streams.append((priority,_face_hypotheses([a],[b],settings)))
    # Full pin/bore fits have fewer free dimensions than exterior planes.
    # Give them their own phase: mixing one cylinder trial with dozens of
    # loose planes could exhaust the budget before the required roll was seen.
    for phase in sorted({p[0] for p,_ in streams}):
        active=[stream for priority,stream in sorted(streams,key=lambda s:s[0]) if priority[0]==phase]
        while active:
            following=[]
            for stream in active:
                proposal=next(stream,None)
                if proposal is not None:
                    yield proposal
                    following.append(stream)
            active=following


def pair_candidates(a_shape, b_shape, fa, fb, settings, budget, geometry=None):
    from .mating import SurfaceIndex, measure_support, support_score
    from .collision import CollisionProbe
    if geometry is None:
        support_a,support_b=SurfaceIndex(fa),SurfaceIndex(fb)
        probe_a,probe_b=CollisionProbe(a_shape,settings.volume_tolerance),CollisionProbe(b_shape,settings.volume_tolerance)
    else:
        (support_a,probe_a),(support_b,probe_b)=geometry
    cylinder_pairs=[(a,b) for a in fa for b in fb if a.kind==b.kind=='cylinder'
                    and {a.role,b.role}=={'inner','outer'} and min(a.angle,b.angle)>=2.2]
    incompatible_cylinders=bool(cylinder_pairs) and not any(
        cylinder_compatible(a,b,settings) for a,b in cylinder_pairs)
    accepted, seen = {}, set()
    pose_geometry={}
    a_box=a_shape.BoundingBox()
    a_bounds=(a_box.xmin,a_box.ymin,a_box.zmin,a_box.xmax,a_box.ymax,a_box.zmax)
    b_box=b_shape.BoundingBox()
    b_corners=np.array([[x,y,z] for x in (b_box.xmin,b_box.xmax)
                        for y in (b_box.ymin,b_box.ymax)
                        for z in (b_box.zmin,b_box.zmax)],dtype=float)
    def pose_box(rotation,shift):
        points=b_corners@rotation.T+shift
        return (float(points[:,0].min()),float(points[:,1].min()),float(points[:,2].min()),
                float(points[:,0].max()),float(points[:,1].max()),float(points[:,2].max()))
    def bounds_gap(first,second):
        gaps=[max(first[i]-second[i+3],second[i]-first[i+3],0.) for i in range(3)]
        return float(np.linalg.norm(gaps))
    counts = dict(proposed=0, collision=0, mismatch=0, accepted=0, errors=0,
                  duplicate_poses=0, support_checks=0, recognition_checks=0,
                  collision_witnesses=0,exact_collision_checks=0)
    def proposals():
        yield from hypotheses(fa,fb,settings,opening_only=True)
        # A confirmed entrance/root fit already constrains the profile frame.
        # Do not spend hundreds of Booleans on unrelated exterior flat faces.
        # Retain ALL verified opening alternatives, including symmetric ones.
        for candidate in accepted.values():
            support=measure_support(support_a,support_b,candidate.rotation,candidate.translation,
                                    settings,budget,exact=True)
            counts['support_checks']+=1
            candidate.evidence['surface_support']=support
        if any(c.evidence['surface_support']['multiwall'] for c in accepted.values()):
            counts['opening_fit_shortcut']=True
            return
        yield from hypotheses(fa,fb,settings,skip_openings=True)
    for a, b, rotation, shift in proposals():
        budget.check()
        key = tuple(np.round(rotation.flatten(), 7))+tuple(np.round(shift, 6))
        proposal=(a.face_id,b.face_id,key)
        if proposal in seen: continue
        seen.add(proposal)
        if key not in pose_geometry and counts["proposed"] >= settings.max_pair_trials:
            counts["truncated"] = True
            break
        if key not in pose_geometry: counts["proposed"] += 1
        else: counts['duplicate_poses'] += 1
        try:
            pose_box_bounds=pose_box(rotation,shift)
            box_gap=bounds_gap(a_bounds,pose_box_bounds)
            if box_gap>settings.max_radial_clearance+settings.distance_tolerance:
                counts["mismatch"]+=1; continue
            if key in pose_geometry:
                moved,collision=pose_geometry[key]
            else:
                collision=probe_a.overlap_lower_bound(probe_b,rotation,shift) if box_gap<=1e-7 else 0.
                if collision>settings.volume_tolerance:
                    moved=None
                    counts['collision_witnesses']+=1
                else:
                    moved=transform_part(b_shape,rotation,shift)
                    collision=0. if box_gap>1e-7 else overlap_volume(a_shape,moved)
                    if box_gap<=1e-7: counts['exact_collision_checks']+=1
                # Disjoint bounding boxes prove zero B-rep intersection; in
                # overlapping cases retain the exact volume calculation.
                pose_geometry[key]=(moved,collision)
            if collision > settings.volume_tolerance:
                counts["collision"] += 1; continue
            evidence = dict(type=a.kind, fixed_face=a.face_id, moving_face=b.face_id,
                            intersection_volume=collision, installation_path_checked=False)
            if a.kind == "plane":
                moved_face = transform_part(b.face, rotation, shift)
                common = a.face.intersect(moved_face).Area()
                coverage_large=common/max(a.area,b.area)
                coverage_small=common/min(a.area,b.area)
                exact=plane_compatible(a,b,settings)
                # A smaller mating patch may sit fully on a larger planar
                # face. Dividing by the larger face incorrectly rejected such
                # real joints (e.g. 1385 mm² contact on a 3437 mm² host face).
                # Require the smaller patch to be substantially covered, and
                # retain near-total coverage for congruent faces.
                required=(1-settings.face_relative_tolerance if exact else
                          settings.min_mating_patch_coverage)
                measured=coverage_large if exact else coverage_small
                if measured < required:
                    counts["mismatch"] += 1; continue
                evidence.update(contact_area=common, contour_coverage=coverage_large,
                                smaller_face_coverage=coverage_small,coverage_measure="smaller_face" if not exact else "congruent_face",
                                required_coverage=required,
                                axis=a.axis.tolist(),origin=a.origin.tolist(),
                                tangent=(a.openings[0]['tangents'][0] if a.openings else a.tangents[0]).tolist())
                # Rank joints by both how fully the mating patch is covered
                # and how much of the larger patch it explains. The first
                # term accepts a key seated on a host face; the second keeps
                # a tiny arbitrary contact from outranking a real joint.
                # Bound incidental flat contact below constrained fits. Its
                # area still orders equally covered planes monotonically.
                root_area=np.sqrt(common)
                score = 10*coverage_small+10*coverage_large+9*root_area/(root_area+10)
            else:
                axis_error = np.linalg.norm(np.cross(a.axis, rotation@b.axis))
                origin = rotation@b.origin+shift
                radial_error = np.linalg.norm(np.cross(origin-a.origin, a.axis))
                p0 = np.dot(origin-a.origin,a.axis)
                p1 = p0+np.dot(rotation@b.axis,a.axis)*b.length
                engagement = min(a.length,max(p0,p1))-max(0.,min(p0,p1))
                arc_engagement=angular_overlap(a,b,rotation)
                if (axis_error > 1e-6 or radial_error > settings.distance_tolerance or
                    engagement < .8*min(a.length,b.length) or arc_engagement < .8*min(a.angle,b.angle)):
                    counts["mismatch"] += 1; continue
                # This affects ranking only, not acceptance. Approximate the
                # cylindrical support area from matched surfaces and axial
                # engagement instead of intersecting every full-solid face pair.
                area_proxy=min(a.area,b.area)*engagement/max(min(a.length,b.length),1e-12)
                evidence.update(radial_clearance=abs(a.radius-b.radius), axial_engagement=engagement,
                    axis_error=axis_error, radial_axis_error=radial_error,
                    contact_area_proxy=area_proxy,
                    angular_engagement=arc_engagement,
                    axis=a.axis.tolist(),origin=a.origin.tolist(),partial_cylinder=min(a.angle,b.angle)<6.28318,
                    contact_kind="coaxial_fit_with_clearance" if abs(a.radius-b.radius)>settings.distance_tolerance else "cylindrical_contact")
                score = 80+engagement/min(a.length,b.length)+np.log1p(area_proxy)
            if key not in accepted or score>accepted[key].score:
                accepted[key]=Candidate(rotation, shift, float(score), evidence)
            counts["accepted"] += 1
        except Exception as error:
            from .search import Limit
            if isinstance(error,Limit): raise
            counts["errors"] += 1
            counts.setdefault("error_examples", [])
            if len(counts["error_examples"]) < 3: counts["error_examples"].append(str(error))
    candidates=list(accepted.values())
    for candidate in candidates:
        support=measure_support(support_a,support_b,candidate.rotation,candidate.translation,
                                settings,budget)
        candidate.evidence['support_proposal']=support
        candidate.evidence['single_surface_score']=candidate.score
        candidate.score=(support_score(support) if support['multiwall'] else candidate.score)
    candidates.sort(key=lambda c:-c.score)
    # A prolific contact-face pair can produce many nearly tied anchor fits.
    # Taking only the global top-N used to spend the whole recognition budget
    # on those fits and never inspect another potential mating surface. Round
    # robin by face pair so the bounded B-rep recognizer sees a diverse set of
    # hypotheses while preserving their geometric score order.
    by_faces={}
    for candidate in candidates:
        face_pair=(candidate.evidence['fixed_face'],candidate.evidence['moving_face'])
        by_faces.setdefault(face_pair,[]).append(candidate)
    face_groups=sorted(by_faces.values(),key=lambda group:-group[0].score)
    shortlist=[]
    depth=0
    verification_limit=max(16,settings.max_pair_options*2)
    while len(shortlist)<verification_limit:
        added=False
        for group in face_groups:
            if depth<len(group):
                shortlist.append(group[depth]); added=True
                if len(shortlist)>=verification_limit: break
        if not added: break
        depth+=1
    # Confirm the walls before awarding any profile bonus. Approximate bounds
    # are proposal filters, never acceptance evidence.
    for candidate in shortlist:
        support=candidate.evidence.get('surface_support')
        if support is None:
            support=measure_support(support_a,support_b,candidate.rotation,candidate.translation,
                                    settings,budget,exact=True)
            counts['support_checks']+=1
        candidate.evidence['surface_support']=support
        candidate.score=(support_score(support) if support['multiwall'] else
                         candidate.evidence['single_surface_score'])
    # Unverified approximate support must never outrank verified joints.
    for candidate in candidates:
        if 'surface_support' not in candidate.evidence:
            candidate.score=candidate.evidence['single_surface_score']
    # Do not disguise an incompatible pin/bore as a successful assembly by
    # resting an arbitrary end face against the outside of its receiver.
    # An independently verified multiwall interface can still connect them.
    if incompatible_cylinders:
        candidates=[c for c in candidates if c.evidence.get('surface_support',{}).get('multiwall')]
    candidates.sort(key=lambda c:-c.score)
    # Semantic template recognition is expensive and is needed mainly for
    # special motion (latches/bayonets). Generic wall fitting needs no template.
    from .interfaces import describe_interface, bayonet_roots, describe_bayonets
    rotary_a,rotary_b=bayonet_roots(fa,settings.distance_tolerance),bayonet_roots(fb,settings.distance_tolerance)
    if rotary_a or rotary_b:
        for candidate in candidates[:settings.max_pair_options]:
            budget.check()
            moved=transform_part(b_shape,candidate.rotation,candidate.translation)
            try:
                found=describe_bayonets(a_shape,moved,rotary_a,rotary_b,candidate.rotation,
                                       candidate.translation,settings,budget,fa,fb)
                if found:
                    candidate.evidence['recognition']=found
                    candidate.evidence['rotation_required']=True
                    support=candidate.evidence.get('surface_support',{})
                    candidate.score=300.+np.log1p(support.get('contact_area',0.))
            except Exception as error:
                from .search import Limit
                if isinstance(error,Limit): raise
                candidate.evidence['rotary_recognition_warning']=type(error).__name__
    for candidate in candidates[:4]:
        budget.check()
        if (not candidate.evidence.get('rotation_required') and candidate.evidence['type']=='plane'
            and (any(f.openings for f in fa) or any(f.openings for f in fb))):
            counts['recognition_checks']+=1
            moved=transform_part(b_shape,candidate.rotation,candidate.translation)
            try:
                tangent=np.array(candidate.evidence['tangent'])
                walls=candidate.evidence.get('surface_support',{}).get('directions',[])
                if len(walls)>=2:
                    trial=np.cross(walls[0]['normal'],walls[1]['normal'])
                    axis=np.array(candidate.evidence['axis'])
                    if np.linalg.norm(np.cross(trial,axis))>1e-6:
                        tangent=trial
                recognition=describe_interface(a_shape,moved,np.array(candidate.evidence['axis']),
                                               np.array(candidate.evidence['origin']),settings,budget,tangent=tangent)
            except Exception as error:
                from .search import Limit
                if isinstance(error,Limit): raise
                recognition=[]
                candidate.evidence['recognition_warning']=type(error).__name__
            candidate.evidence['recognition']=recognition
            # Recognition describes a donor, not the receiver's fit. Counting
            # recognized fragments used to reward cutting an arbitrary block
            # into several "tongues" and could outrank a fully seated key.
            # Seating is ranked exclusively by the measured mating surfaces.
    # Boundary alignment seats a lug against a clearance-offset channel flank.
    # Also test the nominal angular centre, just as a pin is centred in a bore.
    # Only a measured touching transverse flank can trigger this correction.
    if rotary_a or rotary_b:
        candidates.sort(key=lambda c:-c.score)
        from scipy.spatial.transform import Rotation
        # A nominal pose may already exist as a low-ranked cylinder proposal;
        # promote it rather than suppressing it as a duplicate of that proposal.
        refined=[]; refined_seen=set()
        for candidate in candidates[:4]:
            descriptions=candidate.evidence.get('recognition',[])
            desc=next((d for d in descriptions if d['kind']=='bayonet'),None)
            if desc is None: continue
            axis=np.asarray(desc['rotation'])[:,2]; origin=np.asarray(desc['origin'])
            support=candidate.evidence.get('surface_support',{})
            if not any(abs(np.dot(g['normal'],axis))<.01 and g.get('contact_area',0.)>1e-6
                       for g in support.get('directions',[])): continue
            outer=desc['spec']['radius']+desc['spec']['lug_projection']
            delta=float(np.arcsin(np.clip(desc['clearance']/outer,0.,.99)))
            if delta<1e-8: continue
            for sign in (-1,1):
                budget.check()
                turn=Rotation.from_rotvec(axis*delta*sign).as_matrix()
                r=turn@candidate.rotation; t=turn@(candidate.translation-origin)+origin
                key=tuple(np.round(r.ravel(),7))+tuple(np.round(t,6))
                if key in refined_seen: continue
                refined_seen.add(key)
                moved=transform_part(b_shape,r,t)
                if overlap_volume(a_shape,moved)>settings.volume_tolerance: continue
                contacts=[]
                for a in support_a.faces:
                    if abs(np.dot(a.axis,axis))<.999999: continue
                    for b in support_b.faces:
                        if np.dot(a.axis,r@b.axis)>-.999999: continue
                        if abs(np.dot(r@b.origin+t-a.origin,a.axis))>settings.distance_tolerance: continue
                        common=float(a.face.intersect(transform_part(b.face,r,t)).Area())
                        if common/min(a.area,b.area)>=settings.min_mating_patch_coverage:
                            contacts.append((common,a,b))
                if not contacts: continue
                common,a,b=max(contacts,key=lambda row:row[0])
                found=describe_bayonets(a_shape,moved,rotary_a,rotary_b,r,t,settings,budget,fa,fb)
                if not found: continue
                measured=measure_support(support_a,support_b,r,t,settings,budget,exact=True)
                evidence=dict(type='plane',fixed_face=a.face_id,moving_face=b.face_id,
                    axis=a.axis.tolist(),origin=a.origin.tolist(),tangent=a.tangents[0].tolist(),
                    intersection_volume=0.,contact_area=common,contour_coverage=common/max(a.area,b.area),
                    smaller_face_coverage=common/min(a.area,b.area),coverage_measure='smaller_face',
                    required_coverage=settings.min_mating_patch_coverage,installation_path_checked=False,
                    recognition=found,rotation_required=True,angular_clearance_centered=True,
                    angular_correction_degrees=float(np.degrees(delta*sign)),surface_support=measured)
                refined.append(Candidate(r,t,310.+np.log1p(measured.get('contact_area',0.)),evidence))
        candidates.extend(refined)
        counts['rotary_refinements']=len(refined)
    candidates.sort(key=lambda c:-c.score)
    counts["options_discarded"] = max(0,len(candidates)-settings.max_pair_options)
    return candidates[:settings.max_pair_options], counts
