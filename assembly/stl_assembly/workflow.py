"""STL-only registration, bounded assembly planning and reviewable artifacts."""
from dataclasses import asdict, replace
from html import escape
import json
from pathlib import Path
import shutil
import time
from urllib.parse import quote

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from .geometry import Settings,Budget,SearchLimit,load_stl,MeshQuery
from .registration import register,reference_components,ReferenceFeatures
from .planning import assign,contacts,plan_order
from .triangle_layout import recover_triangle_layout
from .trajectory_views import export_trajectories
from .subset import assign_subset, volume_check
from .subset_view import export_with_extras


def save_json(path,value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temporary.replace(path)


def read_parts(folder,reference_path):
    folder=Path(folder)
    files=sorted(p for p in folder.iterdir() if p.suffix.lower()=='.stl' and p.resolve()!=Path(reference_path).resolve())
    if not files: raise ValueError('В папке компонентов нет STL-файлов')
    if len(files)==1:
        mesh=load_stl(files[0]); shells=mesh.split(only_watertight=False,repair=False)
        if len(shells)<2: raise ValueError('Нужно не менее двух компонентов: отдельные STL либо один STL с раздельными оболочками')
        return {f'part_{i:03d}':shell for i,shell in enumerate(shells)},[str(files[0].resolve())]
    return {p.stem:load_stl(p) for p in files},[str(p.resolve()) for p in files]


def assemble(reference_path,parts_folder,output,settings=None,*,progress=None,cancelled=None,allow_extras=False,previews=True):
    settings=settings or Settings(); settings.validate()
    try: import rtree
    except ImportError as exc:
        raise RuntimeError('Для режима STL нужен rtree. Установите дополнительный набор проекта: pip install -e ".[stl]"') from exc
    output=Path(output).resolve()
    if output.exists() and any(output.iterdir()): raise FileExistsError(f'Папка результата не пуста: {output}')
    output.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    def update(stage):
        if progress: progress(stage)
    update('Чтение STL эталона и компонентов')
    target_mesh=load_stl(reference_path); meshes,input_files=read_parts(parts_folder,reference_path)
    if len(meshes)>512: raise ValueError('Поддерживается до 512 компонентов в одном задании')
    scale=float(np.linalg.norm(target_mesh.extents))
    tolerance=settings.tolerance or max(scale*2e-4,1e-5)
    if tolerance>scale*.02: raise ValueError('Допуск больше 2% размера эталона; проверьте единицы координат')
    queries={name:MeshQuery(mesh,settings.samples,42+i) for i,(name,mesh) in enumerate(meshes.items())}
    reference=MeshQuery(target_mesh,max(512,settings.samples*2),100)
    volumes = dict(checked=False) if allow_extras else volume_check(queries, queries, reference, tolerance)
    report=dict(schema_version='1.0',validation_policy='independent_features_surface_and_material',
        mode='stl_reference_with_extras' if allow_extras else 'stl_reference',guided_by_reference=True,mesh_only=True,
        step_inputs_used=False,pose_ground_truth_used=False,coordinate_frame='reference_STL',
        units='STL coordinate units; no rescaling',tolerance=tolerance,settings=asdict(settings),
        reference=str(Path(reference_path).resolve()),input_files=input_files,
        requested_parts=len(meshes),reference_shells=None,
        mesh_checks={n:dict(watertight=q.closed,faces=len(q.mesh.faces),removed_zero_area_faces=q.mesh.metadata.get('removed_zero_area_faces',0)) for n,q in queries.items()},
        reference_watertight=reference.closed,material_volume_check=volumes,candidates={},contacts=[],
        assembly_plan=dict(status='not_checked',order=[],steps=[]),
        unique_pose_proven=False,continuous_path_proven=False,mechanical_fixation_checked=False)
    poses={}; candidates={}; budget=Budget(settings.max_seconds,cancelled); phase='registration'
    try:
        update('Проверка соответствия треугольников компонентов и эталона')
        layout=recover_triangle_layout(reference_path,input_files,meshes,tolerance,budget,settings.max_states,
                                       allow_extras=allow_extras)
        if layout is not None:
            poses,placement=layout
            report['placement_method']='complete_triangle_layout'
            report['validation_policy']='all_reference_triangles_verified'
            for name in poses:
                report['candidates'][name]=dict(count=1,method='verified_triangle_block')
        else:
            if len(meshes)>64:
                raise ValueError('Для сборок из более чем 64 компонентов эталон должен сохранять треугольники компонентов отдельными блоками')
            report['placement_method']='surface_registration'
            update('Индексирование неизменного STL-эталона')
            shells=reference_components(target_mesh)
            report['reference_shells']=len(shells)
            prepared=ReferenceFeatures(reference.mesh)
            registration = settings
            if allow_extras:
                registration = replace(settings, max_candidates=max(settings.max_candidates, min(len(queries), 32)))
            for i,name in enumerate(sorted(queries,key=lambda n:-queries[n].mesh.area)):
                budget.check()
                update(f'Совмещение с эталоном: {i+1}/{len(queries)} — {name}')
                component_volume = volume_check(queries, (name,), reference, tolerance) if allow_extras else {}
                if (component_volume.get('matches') is False
                        and component_volume['parts_volume'] > component_volume['reference_volume']):
                    values, diagnostics = [], dict(rejected='component_volume_exceeds_reference')
                else:
                    values,diagnostics=register(queries[name],reference,shells,tolerance,registration,budget,prepared)
                candidates[name]=values
                report['candidates'][name]=dict(diagnostics,count=len(values),
                    fits=[{k:v for k,v in c.items() if k!='matrix'} for c in values])
            phase='assignment'
            if allow_extras:
                update('Выбор поднабора, который покрывает весь STL-эталон')
                poses,placement=assign_subset(queries,candidates,reference,tolerance,settings,budget)
                if placement['reference_verified']:
                    report['material_volume_check'] = volume_check(queries, poses, reference, tolerance)
            else:
                update('Совместный выбор положений компонентов')
                poses,placement=assign(queries,candidates,reference,tolerance,settings,budget)
                if volumes.get('matches') is False:
                    placement['reference_verified']=False
        report['placement']=placement
        if placement.get('interrupted'): raise SearchLimit(placement['interrupted'])
        if allow_extras and layout is not None:
            report['material_volume_check'] = volume_check(queries, poses, reference, tolerance)
        if not allow_extras or placement['reference_verified']:
            selected_queries = {name: queries[name] for name in poses} if allow_extras else queries
            phase='contacts'; update('Поиск соседних поверхностей в координатах эталона')
            report['contacts']=contacts(selected_queries,poses,tolerance,scale,budget)
            phase='planning'; update('Поиск порядка установки обратным разбором')
            report['assembly_plan']=plan_order(selected_queries,poses,reference,tolerance,settings,budget,
                                               connections=report['contacts'])
            if layout is not None and report['assembly_plan']['status']=='collision_detected':
                report['assembly_plan']['reference_layout_has_interference']=True
        else:
            report['assembly_plan']['reason'] = 'Поднабор, покрывающий эталон, не найден'
        report['termination']='completed'
    except SearchLimit as exc:
        report['termination']=str(exc); report['interrupted_stage']=phase
        if phase=='registration' and not allow_extras:
            # Keep completed registrations as tentative poses, without claiming a joint assignment.
            poses={name:values[0]['matrix'] for name,values in candidates.items() if values}
        report['assembly_plan'].update(status='not_checked',reason=f'Поиск остановлен на этапе {phase}')
    matched=report.get('placement',{}).get('reference_verified',False)
    if allow_extras:
        report['selection'] = dict(status='verified' if matched else 'unresolved',
            used_parts=sorted(poses) if matched else [],
            extra_parts=sorted(meshes.keys() - poses.keys()) if matched else [],
            unresolved_parts=[] if matched else sorted(meshes))
    planned=report['assembly_plan']['status']=='sampled_sequence_found'
    report.update(installed_parts=len(poses),geometry_matched_within_tolerance=matched,
        status='matched_with_sampled_sequence' if matched and planned else 'matched_order_unresolved' if matched else 'unresolved',
        elapsed_seconds=time.monotonic()-started,
        transforms={n:dict(matrix=m.tolist(),rotation=m[:3,:3].tolist(),translation=m[:3,3].tolist()) for n,m in poses.items()})
    update('Сохранение STL, координат, этапов и отчёта')
    export(meshes,poses,reference.mesh,report,output,previews=previews)
    return report


def export(meshes,poses,reference,report,output,*,previews=True):
    output=Path(output); placed={}
    coordinate_checks={}
    assembly_check=None
    palette=np.array([[68,130,220,255],[240,145,52,255],[65,175,115,255],[180,85,180,255],[205,180,55,255]])
    for i,(name,matrix) in enumerate(poses.items()):
        mesh=meshes[name].copy(); mesh.apply_transform(matrix); placed[name]=mesh
        folder=output/'components'; folder.mkdir(exist_ok=True)
        path=folder/(name+'.stl'); mesh.export(path)
        saved=trimesh.load_mesh(path,process=True)
        forward=cKDTree(saved.vertices).query(mesh.vertices)[0]
        backward=cKDTree(mesh.vertices).query(saved.vertices)[0]
        error=float(max(forward.max(),backward.max()))
        coordinate_checks[name]=dict(max_roundtrip_error=error,within_tolerance=error<=report['tolerance']*1.5,
            expected_bounds=mesh.bounds.tolist(),saved_bounds=saved.bounds.tolist())
        mesh.visual.face_colors=palette[i%len(palette)]
    if placed:
        combined=trimesh.util.concatenate(list(placed.values()))
        combined.export(output/'assembled.stl'); combined.export(output/'assembled.ply')
        saved=trimesh.load_mesh(output/'assembled.stl',process=True)
        error=float(max(cKDTree(saved.vertices).query(combined.vertices)[0].max(),
                        cKDTree(combined.vertices).query(saved.vertices)[0].max()))
        assembly_check=dict(max_roundtrip_error=error,within_tolerance=error<=report['tolerance']*1.5,
            expected_bounds=combined.bounds.tolist(),saved_bounds=saved.bounds.tolist())
    reference_path=Path(report['reference'])
    if reference_path.is_file(): shutil.copyfile(reference_path,output/'reference.stl')
    report['export_coordinate_check']=dict(coordinate_frame='reference_STL',additional_alignment_applied=False,
        checked=bool(placed),passed=bool(placed) and all(c['within_tolerance'] for c in coordinate_checks.values()) and assembly_check['within_tolerance'],
        parts=coordinate_checks,assembly=assembly_check,reference_bounds=reference.bounds.tolist())
    report['saved_geometry_matched_within_tolerance']=bool(report['geometry_matched_within_tolerance'] and report['export_coordinate_check']['passed'])
    if report['geometry_matched_within_tolerance'] and not report['export_coordinate_check']['passed']:
        report['status']='export_precision_insufficient'
    if not previews:
        return
    scene = None
    if report.get('selection', {}).get('status') == 'verified' and report['export_coordinate_check']['passed']:
        extras = {name: meshes[name] for name in report['selection']['extra_parts']}
        scene, layout = export_with_extras(combined, extras, report['tolerance'], output)
        report['selection']['scene'] = layout
    export_trajectories(placed,report['assembly_plan'],report['tolerance'],output)
    save_json(output/'transforms.json',dict(coordinate_frame='reference_STL',additional_alignment_applied=False,parts=report['transforms']))
    save_json(output/'stl_report.json',report)
    preview(meshes,reference,placed,output/'preview.png',scene=scene)
    write_html(report,output)


def preview(inputs,reference,placed,path,*,scene=None):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        from matplotlib.ticker import MaxNLocator
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    except ImportError: return
    figure=plt.figure(figsize=(15,5)); colors=['#4482dc','#f09134','#41af73','#b455b4','#cdb437']
    aligned=[reference]+list(placed.values())
    shared_low=np.min([m.bounds[0] for m in aligned],axis=0); shared_high=np.max([m.bounds[1] for m in aligned],axis=0)
    panels = [('Разбросанные STL', list(inputs.values())), ('Заданный эталон', [reference]),
              ('Найденные положения', list(placed.values()))]
    if scene:
        panels[-1] = ('Сборка и лишние детали', list(scene))
    for column,(title,meshes) in enumerate(panels,1):
        axis=figure.add_subplot(1,3,column,projection='3d'); axis.set_title(title)
        if not meshes: axis.set_axis_off(); continue
        independent_bounds = column == 1 or (column == 3 and scene is not None)
        low=np.min([m.bounds[0] for m in meshes],axis=0) if independent_bounds else shared_low
        high=np.max([m.bounds[1] for m in meshes],axis=0) if independent_bounds else shared_high
        center=(low+high)/2; radius=max(high-low)*.58
        for i,mesh in enumerate(meshes):
            faces=mesh.triangles[::max(1,len(mesh.faces)//4000)]
            color = '#f09134' if column == 3 and scene is not None and i else colors[i % len(colors)]
            axis.add_collection3d(Poly3DCollection(faces,facecolor=color,edgecolor='none',alpha=.9))
        axis.set(xlim=(center[0]-radius,center[0]+radius),ylim=(center[1]-radius,center[1]+radius),zlim=(center[2]-radius,center[2]+radius))
        axis.set_box_aspect((1,1,1)); axis.view_init(25,35)
        if column == 3 and scene is not None:
            # Looking along Y makes the clearances along X visible together.
            axis.set_proj_type('ortho')
            axis.view_init(elev=20, azim=-90)
        if column==1: axis.set_axis_off()
        else:
            axis.set_xlabel('X',fontsize=8); axis.set_ylabel('Y',fontsize=8); axis.set_zlabel('Z',fontsize=8)
            axis.tick_params(labelsize=6)
            for coordinate in (axis.xaxis,axis.yaxis,axis.zaxis): coordinate.set_major_locator(MaxNLocator(3))
    figure.subplots_adjust(top=.86,bottom=.02,left=.01,right=.99,wspace=.01)
    figure.savefig(path,dpi=130); plt.close(figure)


def write_html(report,output):
    labels=dict(matched_with_sampled_sequence='Положения найдены, дискретная последовательность найдена',
        matched_order_unresolved='Положения найдены, порядок установки не подтверждён',unresolved='Полное совмещение пока не найдено',
        export_precision_insufficient='Положения найдены, точности сохранённого STL недостаточно для заданного допуска')
    coverage=report.get('placement',{}).get('coverage') or {}
    body=f'<p><b>{labels[report["status"]]}</b></p><p>Компоненты: {report["installed_parts"]}/{report["requested_parts"]}. Время: {report["elapsed_seconds"]:.2f} с. Допуск: {report["tolerance"]:.6g} единиц STL.</p>'
    body+='<p class="note">Эталон используется непосредственно при поиске положений. Использованы только STL и координаты треугольников, без STEP и исходных поз. Масштаб не изменяется.</p>'
    validation=report.get('placement',{}).get('independent_validation',{})
    exact_layout=validation.get('method')=='complete_triangle_layout'
    if exact_layout:
        body+=f'<p>Проверены все {validation["reference_triangles"]:,} треугольников эталона. Максимальное расхождение координат вершин {coverage["reference_surface_max"]:.6g} ед. STL.</p>'
    elif validation.get('passed') and report.get('placement',{}).get('reference_verified'):
        body+='<p>Независимая проверка пройдена: вершины, центры треугольников и новая выборка поверхности. При отказе проверяется следующий совместный вариант.</p>'
    else: body+='<p>Независимая проверка полной сборки пока не подтверждена.</p>'
    frame=report.get('export_coordinate_check',{})
    body+='<p>Система координат: исходный STL-эталон. Дополнительный перенос, поворот или центрирование результата не применяются. Эталон и результат на картинке имеют одинаковые оси и масштаб.</p>'
    if frame.get('checked'):
        body+='<p>Проверка координат после повторного чтения сохранённых STL: '+('пройдена' if frame['passed'] else 'не пройдена')+'.</p>'
    if not exact_layout:
        body+=f'<p>Покрытие выборки поверхности эталона: {coverage.get("reference_surface_coverage",0):.2%}.</p>'
    volume=report.get('material_volume_check',{})
    if volume.get('checked'): body+='<p>Суммарный объём компонентов согласуется с эталоном: '+('да' if volume['matches'] else 'нет')+'.</p>'
    else: body+='<p>Проверка объёма материала не выполнена: не все сетки замкнуты.</p>'
    if 'selection' in report:
        selection = report['selection']
        body += '<h2>Выбор компонентов</h2>'
        if selection['status'] == 'verified':
            used = len(selection['used_parts'])
            extras = selection['extra_parts']
            body += f'<p>В сборке {used} из {report["requested_parts"]} компонентов. Лишних деталей {len(extras)}.</p>'
            scene_layout = selection.get('scene')
            if scene_layout:
                body += '<p><a href="assembled_with_extras.stl">Сборка и лишние детали STL</a> · '
                body += '<a href="assembled_with_extras.ply">Цветная PLY</a>. '
                body += 'В цветном файле лишние детали показаны оранжевым.</p>'
            if extras:
                body += '<ul>'
                for name in extras:
                    label = escape(name)
                    if scene_layout:
                        label = f'<a href="extras/{quote(name + ".stl")}">{label}</a>'
                    body += f'<li>{label}</li>'
                body += '</ul><p>Одинаковые экземпляры взаимозаменяемы.</p>'
        else:
            body += '<p>Поднабор, покрывающий эталон, пока не найден. Статус компонентов не определён.</p>'
    if (output/'preview.png').exists(): body+='<img src="preview.png" alt="Вход, эталон и результат" style="width:100%">'
    body+='<h2>Преобразования в координаты эталона</h2><table><tr><th>Компонент</th><th>Перенос X, Y, Z</th><th>Вариантов положения</th></tr>'
    for name,p in report['transforms'].items():
        label=escape(name)
        if (output/'components'/(name+'.stl')).is_file():
            label=f'<a href="components/{quote(name + ".stl")}">{label}</a>'
        body+=f'<tr><td>{label}</td><td>{escape(str([round(x,6) for x in p["translation"]]))}</td><td>{report["candidates"].get(name,{}).get("count",0)}</td></tr>'
    body+='</table><p>Полные матрицы поворота и переноса: <a href="transforms.json">transforms.json</a>.</p>'
    body+='<h2>Соседние компоненты</h2><p>Найдены близкие поверхности с противоположными нормалями. Тип крепления и механическая фиксация по этому признаку не подтверждаются.</p><table><tr><th>Компоненты</th><th>Минимальный зазор, ед. STL</th><th>Оценка близкой площади</th></tr>'
    for row in report['contacts']:
        body+=f'<tr><td>{escape(row["first"])} / {escape(row["second"])}</td><td>{row["min_surface_gap"]:.6g}</td><td>{row["approximate_contact_area"]:.6g}</td></tr>'
    body+='</table><h2>Порядок установки</h2>'
    plan=report['assembly_plan']
    if (output/'trajectories/index.html').is_file():
        body+='<p><a href="trajectories/index.html"><strong>Открыть пошаговую сборку и траектории</strong></a></p>'
    if plan['order']:
        body+='<ol>'+''.join(f'<li>{escape(name)}</li>' for name in plan['order'])+'</ol>'
    else: body+='<p>'+escape(plan.get('reason','Последовательность не подтверждена'))+'</p>'
    if plan.get('reference_layout_has_interference'):
        body+='<p class="note">Положения полностью воспроизведены. В этих координатах проверка обнаружила проникновение деталей, поэтому бесстолкновительный порядок не подтверждён.</p>'
    body+='<p>Проверяются прямые перемещения и обходы по трёхмерной сетке. Поворотные установки, резьба и упругая деформация не исследуются. Отсутствие найденного пути не доказывает невозможность сборки. Непрерывная бесстолкновительность и механическая фиксация не подтверждены.</p>'
    if report['transforms']: body+='<p><a href="assembled.stl">Собранная STL</a> · <a href="assembled.ply">Цветная PLY</a> · <a href="reference.stl">Эталон в той же системе координат</a></p>'
    body+='<p><a href="stl_report.json">Полный отчёт JSON</a>. Симметрии и скрытые внутренние поверхности могут оставлять несколько допустимых положений.</p>'
    page=('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Сборка STL по эталону</title><style>body{font:16px system-ui;max-width:1100px;margin:32px auto;padding:0 20px;color:#172238;background:#f7f9fc}'
        'table{border-collapse:collapse;width:100%}td,th{padding:10px;border:1px solid #ccd5e2;text-align:left}th{background:#e8eef8}.note{padding:16px;background:#fff2cd}a{color:#2158a8}</style>'
        '<h1>Сборка STL по заданному эталону</h1>'+body+'</html>')
    (output/'report.html').write_text(page,encoding='utf-8')


def run_job(config,progress=None):
    root=Path(config['output']).resolve(); root.mkdir(parents=True,exist_ok=True)
    if any(p.name not in ('run_config.json','run.log','cancel.request') for p in root.iterdir()): raise FileExistsError(root)
    save_json(root/'run_config.json',config)
    def update(stage):
        record=dict(processed=0,total=1,stage=stage)
        save_json(root/'progress.json',record)
        print(stage,flush=True)
        if progress: progress(record)
    settings=Settings(max_seconds=float(config.get('search_seconds',90)),tolerance=float(config.get('stl_tolerance',0)))
    mode = config.get('mode', 'stl_reference')
    report=assemble(config['reference_stl'],config['source'],root/'result',settings,progress=update,
                    cancelled=lambda:(root/'cancel.request').exists(), allow_extras=mode == 'stl_reference_with_extras')
    summary=dict(mode=mode,status='cancelled' if report['termination']=='cancelled' else 'completed',
        processed=1,requested=1,failed=int(not report['saved_geometry_matched_within_tolerance']),
        warnings=int(report['assembly_plan']['status']!='sampled_sequence_found'),report=report)
    save_json(root/'summary.json',summary)
    (root/'report.html').write_text('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=result/report.html"><a href="result/report.html">Открыть отчёт STL</a>',encoding='utf-8')
    save_json(root/'progress.json',dict(processed=1,total=1,stage='Проверка STL завершена'))
    return summary
