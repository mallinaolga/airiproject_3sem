"""Finite pose hypotheses followed by real B-rep mating and collision checks."""
from dataclasses import dataclass
import numpy as np
from .features import basis
from ..assembly_validation import transform_part, overlap_volume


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


def potentially_compatible(fa,fb,settings):
    return any((a.kind==b.kind=='plane' and (plane_compatible(a,b,settings) or boundary_compatible(a,b,settings))) or
        expanded_plane_compatible(a,b,fa,fb,settings) or
        (a.kind==b.kind=='cylinder' and {a.role,b.role}=={'inner','outer'} and
         0 <= (a.radius-b.radius if a.role=='inner' else b.radius-a.radius)+settings.distance_tolerance <=
         settings.max_radial_clearance+settings.distance_tolerance) for a in fa for b in fb)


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
                if {a.role,b.role} != {"inner","outer"}: continue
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


def hypotheses(features_a, features_b, settings):
    """Opening footprints first, then fair rounds across face pairs.

    Previously the first face's anchors could consume the entire pair budget.
    Missing shoulder footprints locate a socket/tongue even when their host
    faces have unequal areas and centroids displaced by a Boolean slot cut.
    """
    opening_pairs=[]
    for a in features_a:
        for b in features_b:
            for oa in a.openings:
                for ob in b.openings:
                    wa,wb=oa['sizes'][0],ob['sizes'][0]
                    if abs(wa-wb)>max(2*settings.max_radial_clearance,.08*max(wa,wb)):
                        continue
                    opening_pairs.append((abs(wa-wb),a,b,oa,ob))
    opening_pairs.sort(key=lambda p:p[0])
    for _,a,b,oa,ob in opening_pairs:
        for u in oa['tangents']:
            for v in ob['tangents']:
                for sign in (-1,1):
                    r=basis(sign*u,-a.axis)@basis(v,b.axis).T
                    yield a,b,r,oa['origin']-r@ob['origin']

    streams=[]
    for a in features_a:
        for b in features_b:
            if a.kind!=b.kind: continue
            if a.kind=='plane':
                exact=plane_compatible(a,b,settings) or boundary_compatible(a,b,settings)
                if not exact and not expanded_plane_compatible(a,b,features_a,features_b,settings):
                    continue
                priority=(1 if exact else 2,-min(a.area,b.area))
            else:
                if {a.role,b.role}!={'inner','outer'}: continue
                priority=(0,abs(a.radius-b.radius))
            streams.append((priority,_face_hypotheses([a],[b],settings)))
    active=[stream for _,stream in sorted(streams,key=lambda s:s[0])]
    while active:
        following=[]
        for stream in active:
            proposal=next(stream,None)
            if proposal is not None:
                yield proposal
                following.append(stream)
        active=following


def pair_candidates(a_shape, b_shape, fa, fb, settings, budget):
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
    counts = dict(proposed=0, collision=0, mismatch=0, accepted=0, errors=0)
    for a, b, rotation, shift in hypotheses(fa, fb, settings):
        budget.check()
        key = tuple(np.round(rotation.flatten(), 7))+tuple(np.round(shift, 6))
        proposal=(a.face_id,b.face_id,key)
        if proposal in seen: continue
        seen.add(proposal)
        if counts["proposed"] >= settings.max_pair_trials:
            counts["truncated"] = True
            break
        counts["proposed"] += 1
        try:
            pose_box_bounds=pose_box(rotation,shift)
            box_gap=bounds_gap(a_bounds,pose_box_bounds)
            if box_gap>settings.max_radial_clearance+settings.distance_tolerance:
                counts["mismatch"]+=1; continue
            if key in pose_geometry:
                moved,collision=pose_geometry[key]
            else:
                moved=transform_part(b_shape,rotation,shift)
                # Disjoint bounding boxes prove zero B-rep intersection; in
                # overlapping cases retain the exact volume calculation.
                collision=0. if box_gap>1e-7 else overlap_volume(a_shape,moved)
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
                                axis=a.axis.tolist(),origin=a.origin.tolist())
                # Rank joints by both how fully the mating patch is covered
                # and how much of the larger patch it explains. The first
                # term accepts a key seated on a host face; the second keeps
                # a tiny arbitrary contact from outranking a real joint.
                # Surface area is deliberately not log-compressed: among
                # equally well seated patches, a broad, load-bearing mate is
                # stronger evidence than a tiny incidental touch.
                score = 10*coverage_small+10*coverage_large+.5*np.sqrt(common)
            else:
                axis_error = np.linalg.norm(np.cross(a.axis, rotation@b.axis))
                origin = rotation@b.origin+shift
                radial_error = np.linalg.norm(np.cross(origin-a.origin, a.axis))
                p0 = np.dot(origin-a.origin,a.axis)
                p1 = p0+np.dot(rotation@b.axis,a.axis)*b.length
                engagement = min(a.length,max(p0,p1))-max(0.,min(p0,p1))
                if axis_error > 1e-6 or radial_error > settings.distance_tolerance or engagement < .8*min(a.length,b.length):
                    counts["mismatch"] += 1; continue
                # This affects ranking only, not acceptance. Approximate the
                # cylindrical support area from matched surfaces and axial
                # engagement instead of intersecting every full-solid face pair.
                area_proxy=min(a.area,b.area)*engagement/max(min(a.length,b.length),1e-12)
                evidence.update(radial_clearance=abs(a.radius-b.radius), axial_engagement=engagement,
                    axis_error=axis_error, radial_axis_error=radial_error,
                    contact_area_proxy=area_proxy,
                    axis=a.axis.tolist(),origin=a.origin.tolist(),partial_cylinder=min(a.angle,b.angle)<6.28318,
                    contact_kind="coaxial_fit_with_clearance" if abs(a.radius-b.radius)>settings.distance_tolerance else "cylindrical_contact")
                score = 30+engagement/min(a.length,b.length)+np.log1p(area_proxy)
            if key not in accepted or score>accepted[key].score:
                accepted[key]=Candidate(rotation, shift, float(score), evidence)
            counts["accepted"] += 1
        except Exception as error:
            from .search import Limit
            if isinstance(error,Limit): raise
            counts["errors"] += 1
            counts.setdefault("error_examples", [])
            if len(counts["error_examples"]) < 3: counts["error_examples"].append(str(error))
    candidates=sorted(accepted.values(),key=lambda c:-c.score)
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
    while len(shortlist)<settings.max_pair_options:
        added=False
        for group in face_groups:
            if depth<len(group):
                shortlist.append(group[depth]); added=True
                if len(shortlist)>=settings.max_pair_options: break
        if not added: break
        depth+=1
    # Recognize the actual interface of the diversified leading hypotheses,
    # without labels or construction metadata.
    from .interfaces import describe_interface
    for candidate in shortlist:
        budget.check()
        if candidate.evidence['type']=='plane':
            moved=transform_part(b_shape,candidate.rotation,candidate.translation)
            try:
                recognition=describe_interface(a_shape,moved,np.array(candidate.evidence['axis']),
                                               np.array(candidate.evidence['origin']),settings,budget)
            except Exception as error:
                from .search import Limit
                if isinstance(error,Limit): raise
                recognition=[]
                candidate.evidence['recognition_warning']=type(error).__name__
            candidate.evidence['recognition']=recognition
            # Exact B-rep recognition is stronger evidence than incidental
            # broad planar contact, so it must materially affect branch order.
            candidate.score+=100*len(recognition)
    candidates.sort(key=lambda c:-c.score)
    counts["options_discarded"] = max(0,len(candidates)-settings.max_pair_options)
    return candidates[:settings.max_pair_options], counts
