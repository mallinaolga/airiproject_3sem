"""Rigid registration of each component against coordinates of an STL target."""
from itertools import permutations
import numpy as np
import trimesh
from scipy.spatial import cKDTree
from .geometry import transform,rigid_fit,frame_seeds,surface_frame,inverse_points


def planar_patches(mesh):
    result=[]
    for group in mesh.facets:
        patch=trimesh.Trimesh(vertices=mesh.vertices,faces=mesh.faces[group],process=False)
        if patch.area<=max(mesh.area*1e-12,1e-20): continue
        center,axes=surface_frame(patch); normal=mesh.face_normals[group[0]]
        u=axes[:,-1]; u-=normal*np.dot(u,normal); u/=np.linalg.norm(u)
        basis=np.column_stack([u,np.cross(normal,u),normal])
        result.append((patch.area,center,basis))
    return sorted(result,key=lambda p:-p[0])


class ReferenceFeatures:
    """The target stays fixed; build its geometric indices once for all parts."""
    def __init__(self,mesh):
        self.patches=planar_patches(mesh)
        self.triangles=np.asarray(mesh.triangles)
        lengths=np.sort(np.linalg.norm(self.triangles-np.roll(self.triangles,1,axis=1),axis=2),axis=1)
        self.length_tree=cKDTree(lengths)


def patch_seeds(mesh,reference,budget,prepared=None):
    """Planar-area moments survive retessellation and can match exterior-only targets."""
    targets=prepared.patches if prepared is not None else planar_patches(reference)
    for area,center,basis in planar_patches(mesh)[:64]:
        budget.check()
        matches=[p for p in targets if abs(p[0]/area-1)<.015]
        if len(matches)>24: matches=[matches[i] for i in np.linspace(0,len(matches)-1,24,dtype=int)]
        for _,target,target_basis in matches:
            for angle in (0,np.pi/2,np.pi,3*np.pi/2):
                c,s=np.cos(angle),np.sin(angle)
                rotation=target_basis@np.array([[c,-s,0],[s,c,0],[0,0,1]])@basis.T
                matrix=np.eye(4); matrix[:3,:3]=rotation; matrix[:3,3]=target-rotation@center
                yield matrix,None


def triangle_seeds(mesh,reference,tolerance,budget,maximum,prepared=None):
    a=np.asarray(mesh.triangles); b=prepared.triangles if prepared is not None else np.asarray(reference.triangles)
    lengths=lambda x: np.sort(np.linalg.norm(x-np.roll(x,1,axis=1),axis=2),axis=1)
    la=lengths(a); tree=prepared.length_tree if prepared is not None else cKDTree(lengths(b))
    ranked=np.argsort(mesh.area_faces)[::-1]
    ids=list(ranked[:32])+list(np.linspace(0,len(a)-1,min(64,len(a)),dtype=int))
    count=0
    for i in dict.fromkeys(ids):
        budget.check()
        matches=tree.query_ball_point(la[i],max(tolerance*2,np.max(la[i])*2e-6))
        if not matches: continue
        matches=np.asarray(matches)[np.linspace(0,len(matches)-1,min(32,len(matches)),dtype=int)]
        for j in matches:
            for order in permutations(range(3)):
                target=b[j,list(order)]
                if np.max(np.abs(np.linalg.norm(a[i]-np.roll(a[i],1,axis=0),axis=1)-
                                 np.linalg.norm(target-np.roll(target,1,axis=0),axis=1)))>tolerance*3: continue
                matrix=rigid_fit(a[i],target)
                # Surface orientation must be preserved; reflections are never permitted.
                if np.dot(matrix[:3,:3]@mesh.face_normals[i],reference.face_normals[j])<.9: continue
                yield matrix,None
                count+=1
                if count>=maximum: return


def reference_components(reference):
    # STL has no part names. Topological shells are merely optional registration seeds.
    return [s for s in reference.split(only_watertight=False,repair=False) if len(s.faces)>=4 and s.area>0]


def candidate_fit(query,target,matrix,tolerance):
    points=transform(query.points,matrix)
    _,distance,faces=target.near(points)
    near=distance<=tolerance
    allowed=near.copy()
    if target.closed and not near.all(): allowed[~near]=target.mesh.contains(points[~near])
    normals=query.normals@matrix[:3,:3].T
    exposed=near&(np.einsum('ij,ij->i',normals,target.mesh.face_normals[faces])>.5)
    fraction=float(np.mean(allowed)); visible=float(np.mean(exposed))
    residual=float(np.sqrt(np.mean(distance[exposed]**2))) if exposed.any() else None
    score=1000*fraction+100*visible-(residual/tolerance if residual is not None else 100)
    return dict(matrix=matrix,fit_fraction=fraction,exposed_fraction=visible,
                surface_rms=residual,score=score,accepted=fraction>=.985 and visible>=.06)


def refine(query,target,matrix,tolerance,budget):
    current=matrix.copy()
    for _ in range(12):
        budget.check()
        points=transform(query.points,current); closest,distances,faces=target.near(points)
        normal_match=np.einsum('ij,ij->i',query.normals@current[:3,:3].T,target.mesh.face_normals[faces])>.4
        ids=np.flatnonzero(normal_match)
        if len(ids)<12: break
        ids=ids[np.argsort(distances[ids])[:max(12,int(len(ids)*.8))]]
        step=rigid_fit(points[ids],closest[ids]); current=step@current
        if np.max(np.linalg.norm(transform(points[ids],step)-points[ids],axis=1))<tolerance*.02: break
    return current


def register(query,reference,components,tolerance,settings,budget,prepared=None):
    seeds=[(np.eye(4),None)]
    for slot,component in enumerate(components):
        area_error=abs(component.area/query.mesh.area-1)
        if area_error>.035: continue
        if query.closed and component.is_watertight and abs(abs(component.volume)/abs(query.mesh.volume)-1)>.035: continue
        seeds.extend((matrix,slot) for matrix in frame_seeds(query.mesh,component))
    seeds.extend(patch_seeds(query.mesh,reference.mesh,budget,prepared))
    seeds.extend(triangle_seeds(query.mesh,reference.mesh,tolerance,budget,settings.max_triangle_seeds,prepared))
    coarse=[]; seen=set()
    for matrix,slot in seeds:
        budget.check()
        key=tuple(np.round(matrix[:3].ravel(),5))
        if key in seen: continue
        seen.add(key)
        distances,_=reference.tree.query(transform(query.vertices,matrix))
        cost=float(np.mean(np.minimum(distances/tolerance,10)))
        coarse.append((cost,slot,matrix))
    coarse.sort(key=lambda c:c[0])
    # Keep several destinations, rather than spending all hypotheses on one shell.
    chosen=[]; slots=set()
    for row in coarse:
        if row[1] is not None and row[1] not in slots:
            chosen.append(row); slots.add(row[1])
    centers=[transform(query.mesh.centroid[None],row[2])[0] for row in chosen]
    # Distinct destinations survive even if many equally good triangle matches
    # at one location precede them. This matters for exterior-only references.
    for row in coarse:
        center=transform(query.mesh.centroid[None],row[2])[0]
        if not any(np.linalg.norm(center-old)<=tolerance*4 for old in centers):
            chosen.append(row); centers.append(center)
            if len(chosen)>=32: break
    chosen.extend(row for row in coarse[:48] if not any(row is old for old in chosen))
    chosen=chosen[:max(48,len(slots))]
    accepted=[]
    for _,slot,matrix in chosen:
        budget.check()
        result=candidate_fit(query,reference,matrix,tolerance)
        # A low exposed fraction can simply mean hidden mating faces. Do not
        # run ICP on an already accurate placement or drift away from exact seeds.
        needs_refinement=(not result['accepted'] or result['surface_rms'] is None
                          or result['surface_rms']>tolerance*.05)
        if needs_refinement and result['fit_fraction']>.5:
            refined=candidate_fit(query,reference,refine(query,reference,matrix,tolerance,budget),tolerance)
            if refined['score']>result['score']: result=refined
        if not result['accepted']: continue
        matrix=result['matrix']; duplicate=False
        for old in accepted:
            relative=inverse_points(transform(query.vertices,matrix),old['matrix'])
            distances,_=query.tree.query(relative)
            if distances.max()<=tolerance*1.5: duplicate=True; break
        if duplicate: continue
        result['target_shell']=slot; accepted.append(result)
    accepted.sort(key=lambda c:c['score'],reverse=True)
    groups=[]
    for candidate in accepted:
        center=transform(query.mesh.centroid[None],candidate['matrix'])[0]
        for old,values in groups:
            if np.linalg.norm(center-old)<=tolerance*4:
                values.append(candidate); break
        else: groups.append((center,[candidate]))
    diversified=[]
    for index in range(max((len(values) for _,values in groups),default=0)):
        diversified.extend(values[index] for _,values in groups if index<len(values))
    # A shell match is only a seed: all accepted poses were checked against the full reference.
    return diversified[:settings.max_candidates],dict(generated_seeds=len(seeds),unique_seeds=len(seen),checked_poses=len(chosen),
        destination_groups=len(groups),accepted_before_limit=len(accepted),candidate_limit=settings.max_candidates,
        truncated=len(accepted)>settings.max_candidates)
