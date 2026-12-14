"""Shared basic checks and metrics. No mechanical constraint proof is implied."""
import csv
from html import escape
from itertools import combinations
from pathlib import Path
import numpy as np
from .export import placed_shapes
from .preparation import save_json


def check(value=None, reason=''):
    return dict(status='not_checked' if value is None else 'pass' if value else 'fail', reason=reason)


def structure_errors(parts, report):
    errors=[]
    solution=report.get('solution', {})
    if not isinstance(solution, dict): return ['solution должен быть словарём']
    poses=solution.get('placements', {})
    if not isinstance(poses, dict) or not poses: return ['Нет установленных деталей']
    for name,p in poses.items():
        if name not in parts: errors.append(f'Неизвестная деталь: {name}')
        try:
            r,t=np.asarray(p['rotation'],float),np.asarray(p['translation'],float)
            if (r.shape!=(3,3) or t.shape!=(3,) or not np.isfinite(r).all() or not np.isfinite(t).all()
                or not np.allclose(r.T@r,np.eye(3),atol=1e-6) or not np.isclose(np.linalg.det(r),1,atol=1e-6)):
                errors.append(f'{name}: преобразование не является конечным жёстким движением')
        except (KeyError,TypeError,ValueError): errors.append(f'{name}: некорректное преобразование')
    order=solution.get('order',[])
    if len(order)!=len(set(order)) or set(order)!=set(poses): errors.append('Порядок установки не соответствует placements')
    for edge in solution.get('connections',[]):
        if edge.get('fixed') not in poses or edge.get('moving') not in poses or edge.get('fixed')==edge.get('moving'):
            errors.append('Некорректные концы соединения')
    return errors


def graph_groups(names, edges):
    adjacency={n:set() for n in names}; pairs=set()
    for edge in edges:
        a,b=edge.get('fixed'),edge.get('moving')
        if a in adjacency and b in adjacency and a!=b:
            adjacency[a].add(b); adjacency[b].add(a); pairs.add(tuple(sorted((a,b))))
    unseen=set(names); groups=[]
    while unseen:
        pending=[min(unseen)]; group=set()
        while pending:
            n=pending.pop()
            if n in group: continue
            group.add(n); unseen.discard(n); pending.extend(adjacency[n]-group)
        groups.append(sorted(group))
    return groups,pairs


def summarize(parts, report, evaluation, reference=None, truth=None, expected_connections=None):
    errors=structure_errors(parts,report)
    solution=report.get('solution',{})
    if not isinstance(solution,dict): solution={}
    poses=solution.get('placements',{})
    if not isinstance(poses,dict): poses={}
    names=set(poses)&set(parts); edges=solution.get('connections',[])
    groups,predicted=graph_groups(names,edges)
    checks=dict(structure=check(not errors,'; '.join(errors)), complete=check(names==set(parts)),
        geometry=check(evaluation.get('all_valid')), collisions=check(evaluation.get('collision_free')),
        local_connections=check(evaluation.get('connections_valid'),'Проверены выбранные поверхности и посадки, без доказательства механической фиксации.'),
        connected_graph=check(len(groups)==1 and bool(names),'Связность заявленного графа; не доказательство жёсткости.'),
        sampled_paths=check(True if report.get('installation_path_checked') else None,'Сохранённая дискретная проверка сборщика; повторная проверка движения не выполнена.'),
        reference=check(evaluation.get('matches_reference') if reference is not None and evaluation.get('global_alignment') else None,
            'После общего выравнивания. Поиск регистрации конечный.'),
        constraint_system=check(), degrees_of_freedom=check(), fastener_locking=check(), continuous_path=check())
    rows=evaluation.get('intersections',[]); tol=report.get('settings',{}).get('volume_tolerance',1e-5)
    measured=evaluation.get('collision_free') is not None
    metrics=dict(requested_parts=len(parts), installed_parts=len(names), completeness=len(names)/len(parts) if parts else 0,
        valid_parts=len(names) if evaluation.get('all_valid') is True else None,
        collision_pairs=sum(c['volume']>tol for c in rows) if measured else None,
        overlap_volume_mm3=sum(c['volume'] for c in rows) if measured else None,
        declared_connections=len(edges), verified_connections=sum(bool(c.get('valid')) for c in evaluation.get('connection_checks',[])) if evaluation.get('connections_valid') is not None else None,
        connected_components=len(groups), search_seconds=report.get('elapsed_seconds'), states=report.get('states'), backtracks=report.get('backtracks'),
        symmetric_difference_mm3=evaluation.get('symmetric_difference_volume'), relative_volume_difference=None,
        mean_position_error_mm=None, max_position_error_mm=None,
        mean_frame_rotation_error_deg=None, max_frame_rotation_error_deg=None,
        connection_precision=None, connection_recall=None)
    if reference and metrics['symmetric_difference_mm3'] is not None:
        volume=sum(s.Volume() for s in reference.values())
        metrics['relative_volume_difference']=metrics['symmetric_difference_mm3']/volume if volume else None
    per_part=[]; alignment=evaluation.get('global_alignment')
    if reference and alignment and not errors:
        r,t=np.asarray(alignment['rotation']),np.asarray(alignment['translation']); shapes=placed_shapes(parts,solution)
        differences=evaluation.get('component_difference_volumes',[])
        for i,pair in enumerate(evaluation.get('component_assignment',[])):
            name,expected=pair['reconstructed'],pair['reference']
            center=r@np.asarray(shapes[name].Center().toTuple())+t
            distance=float(np.linalg.norm(center-np.asarray(reference[expected].Center().toTuple())))
            angle=None
            if truth and name==expected and name in truth:
                delta=r@np.asarray(poses[name]['rotation'])@np.asarray(truth[name]['rotation'])
                angle=float(np.degrees(np.arccos(np.clip((np.trace(delta)-1)/2,-1.,1.))))
            per_part.append(dict(part=name,reference=expected,position_error_mm=distance,frame_rotation_error_deg=angle,
                geometry_matches_reference=differences[i]<=tol if i<len(differences) else None))
        for key in ('position_error_mm','frame_rotation_error_deg'):
            values=[p[key] for p in per_part if p[key] is not None]
            if values: metrics['mean_'+key]=float(np.mean(values)); metrics['max_'+key]=max(values)
    if expected_connections is not None:
        expected={tuple(sorted(pair)) for pair in expected_connections}; hits=len(predicted&expected)
        metrics['connection_precision']=hits/len(predicted) if predicted else None
        metrics['connection_recall']=hits/len(expected) if expected else None
    required=('structure','complete','geometry','collisions','local_connections','connected_graph')
    status='basic_checks_passed' if all(checks[k]['status']=='pass' for k in required) else 'invalid' if any(checks[k]['status']=='fail' for k in required) else 'incomplete_assessment'
    return dict(schema_version='1.0',status=status,checks=checks,metrics=metrics,per_part=per_part,
        connected_groups=groups,missing_parts=sorted(set(parts)-names),errors=errors,reference_available=reference is not None,
        reference_used_by_search=report.get('reference_used_by_search',False),
        limitations=['Степени свободы, разрешимость системы сопряжений и механическая фиксация пока не проверяются.',
            'Углы относятся к маркированным базисам: симметричные детали могут совпадать геометрически при ненулевом угле.',
            'Положение оценивается по центрам масс после общего выравнивания. Для частичной сборки метрики охватывают установленные детали.',
            'Не проверенные свойства не считаются успешной проверкой.'])


def assess(parts, report, reference=None, *, truth=None, expected_connections=None, max_seconds=30):
    from .evaluation import evaluate, verify_connections
    from assembly.design.assembly_validation import overlap_volume
    errors=structure_errors(parts,report)
    if errors:
        evaluation=dict(all_valid=False,collision_free=None,connections_valid=None)
    elif reference is not None:
        evaluation=evaluate(parts,report,reference,truth=truth,max_seconds=max_seconds)
    else:
        shapes=placed_shapes(parts,report['solution'])
        intersections=[dict(first=a,second=b,volume=overlap_volume(shapes[a],shapes[b])) for a,b in combinations(shapes,2)]
        try:
            connections=verify_connections(shapes,report)
            valid=len(connections)>=len(shapes)-1 and all(c['valid'] for c in connections)
        except (KeyError,ValueError,TypeError,IndexError) as exc:
            connections=[]; valid=None; errors.append(f'Не удалось проверить поверхности: {exc}')
        evaluation=dict(all_valid=all(s.isValid() and len(s.Solids())==1 for s in shapes.values()),
            intersections=intersections,collision_free=all(c['volume']<=report['settings']['volume_tolerance'] for c in intersections),
            connection_checks=connections,connections_valid=valid)
    result=summarize(parts,report,evaluation,reference,truth,expected_connections)
    result['errors']=errors
    return result,evaluation


CHECK_LABELS=dict(structure='Формат результата и преобразования',complete='Установлены все входные компоненты',
    geometry='Корректность геометрии',collisions='Отсутствие пересечений',local_connections='Локальные геометрические сопряжения',
    connected_graph='Связность графа',sampled_paths='Дискретная проверка движения сборщиком',reference='Точное совпадение с эталоном',
    constraint_system='Разрешимость системы сопряжений',degrees_of_freedom='Механические степени свободы',
    fastener_locking='Затяжка крепежа и фиксация защёлок',continuous_path='Непрерывная проверка траектории')
METRIC_LABELS=dict(requested_parts='Входных компонентов',installed_parts='Установлено компонентов',completeness='Доля установленных компонентов',
    valid_parts='Валидных установленных тел',
    collision_pairs='Пар с пересечением',overlap_volume_mm3='Сумма пересечений, мм³',declared_connections='Заявлено соединений',
    verified_connections='Геометрически подтверждено',connected_components='Связных групп',search_seconds='Время поиска, с',
    states='Состояний поиска',backtracks='Возвратов поиска',symmetric_difference_mm3='Разность с эталоном, мм³',
    relative_volume_difference='Разность / суммарный объём эталонных деталей',mean_position_error_mm='Средняя ошибка центров масс, мм',
    max_position_error_mm='Максимальная ошибка центров масс, мм',mean_frame_rotation_error_deg='Средний поворот маркированного базиса, °',
    max_frame_rotation_error_deg='Максимальный поворот маркированного базиса, °',connection_precision='Точность восстановленных связей',
    connection_recall='Полнота восстановленных связей')
STATUS_LABELS=dict(pass_='Пройдено',fail='Не пройдено',not_checked='Не проверено',error='Ошибка проверки')
STATUS_LABELS['pass']=STATUS_LABELS.pop('pass_')


def display(value):
    if value is None: return 'Не проверено / нет данных'
    if isinstance(value,bool): return 'Да' if value else 'Нет'
    return f'{value:.6g}' if isinstance(value,float) else str(value)


def html_page(title,body):
    return ('<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)}</title><style>body{{font:16px system-ui;margin:32px auto;max-width:1100px;padding:0 20px;color:#172238;background:#f7f9fc}}'
        'table{border-collapse:collapse;width:100%;margin:16px 0;background:white}td,th{padding:10px;border:1px solid #d5deea;text-align:left;overflow-wrap:anywhere}'
        'th{background:#e8eef8}.pass{color:#17643e}.fail,.error{color:#a72432}.not_checked{color:#6b6474}a{color:#2158a8}.note{padding:16px;background:#fff2cd;border-radius:8px}'
        '</style>'+f'<h1>{escape(title)}</h1>'+body+'</html>')


def write_report(assessment,output,*,evaluation=None):
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    save_json(output/'assessment.json',assessment)
    if evaluation is not None: save_json(output/'evaluation.json',evaluation)
    with (output/'metrics.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream,delimiter=';'); writer.writerow(['metric','description','value'])
        for key,value in assessment['metrics'].items(): writer.writerow([key,METRIC_LABELS.get(key,key),'' if value is None else value])
    body='<p class="note">Базовая геометрическая проверка. Механическая фиксация и степени свободы ещё не подтверждаются.</p>'
    body+='<h2>Проверки</h2><table><tr><th>Свойство</th><th>Результат</th><th>Пояснение</th></tr>'
    for key,c in assessment['checks'].items():
        body+=f'<tr><td>{escape(CHECK_LABELS.get(key,key))}</td><td class="{c["status"]}">{STATUS_LABELS[c["status"]]}</td><td>{escape(c["reason"])}</td></tr>'
    body+='</table><h2>Метрики</h2><p>Поворот маркированного базиса может быть ненулевым при точном совпадении симметричной детали. Совпадение геометрии указано отдельно.</p><table><tr><th>Показатель</th><th>Значение</th></tr>'
    for key,value in assessment['metrics'].items(): body+=f'<tr><td>{escape(METRIC_LABELS.get(key,key))}</td><td>{escape(display(value))}</td></tr>'
    body+='</table><h2>Компоненты после общего выравнивания</h2><table><tr><th>Деталь</th><th>Ошибка центра масс, мм</th><th>Поворот базиса, °</th><th>Геометрия совпадает</th></tr>'
    for row in assessment['per_part']:
        body+='<tr>'+''.join(f'<td>{escape(display(row[k]))}</td>' for k in ('part','position_error_mm','frame_rotation_error_deg','geometry_matches_reference'))+'</tr>'
    body+='</table><ul>'+''.join(f'<li>{escape(note)}</li>' for note in assessment['limitations'])+'</ul>'
    if assessment.get('errors'): body+='<p class="fail">'+escape('; '.join(assessment['errors']))+'</p>'
    if (output/'final.step').exists(): body+='<p><a href="final.step">Итоговая сборка STEP</a> · <a href="final.stl">STL</a></p>'
    body+='<p><a href="assessment.json">Проверки JSON</a> · <a href="metrics.csv">Метрики CSV</a></p>'
    (output/'report.html').write_text(html_page('Оценка сборки',body),encoding='utf-8')
