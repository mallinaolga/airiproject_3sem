"""Reproducible sequential jobs for the desktop launcher; no generator changes."""
from html import escape
import csv
import json
from pathlib import Path
import time
from urllib.parse import quote

from assembly.reconstruction.preparation import save_json

STL_MODES = ('stl_reference', 'stl_reference_with_extras')
MODES = ('generate', 'generate_and_assemble', 'assemble', 'evaluate', *STL_MODES)
RESULT_LABELS=dict(prepared='Подготовлено',error='Ошибка',basic_checks_passed='Базовые проверки пройдены',
    invalid='Базовые проверки не пройдены',incomplete_assessment='Неполная проверка',completed='Завершено',cancelled='Остановлено')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def discover_sources(root, mode='assemble'):
    """Prefer explicit cases; never mistake reference STEP files for loose inputs."""
    root=Path(root).expanduser().resolve()
    if not root.is_dir(): raise ValueError(f'Нет папки: {root}')
    if mode=='evaluate':
        if (root/'search.json').is_file(): return [('result',root)]
        model_roots=sorted(p for p in root.glob('model_*') if p.is_dir()) or [root]
        return [('result',p.parent) for base in model_roots for p in sorted(base.rglob('search.json'))
                if not any(s=='alternatives' or s.startswith('result_before_') for s in p.parts)]
    if root.name=='input' and list(root.glob('*.step')): return [('case',root)]
    for candidate in (root/'case/input',root/'input'):
        if candidate.is_dir(): return [('case',candidate)]
    if (root/'metadata.json').is_file(): return [('assembly',root)]
    model_roots=sorted(p for p in root.glob('model_*') if p.is_dir()) or [root]
    cases=sorted(p for base in model_roots for p in base.rglob('input') if p.is_dir() and p.parent.name=='case' and list(p.glob('*.step')))
    if cases: return [('case',p) for p in cases]
    assemblies=[]
    for path in sorted(root.rglob('metadata.json')):
        try:
            data=read_json(path)
            if data.get('success') and data.get('components'): assemblies.append(('assembly',path.parent))
        except (ValueError,OSError): continue
    if assemblies: return assemblies
    if len(list(root.glob('*.step')))>=2: return [('parts',root)]
    raise ValueError('Не найдены case/input, сборки с metadata.json или отдельные STEP-компоненты.')


def result_inputs(result):
    """Find provenance without inferring an original arrangement from loose bodies."""
    result=Path(result)
    task=result.parent/'task.json'
    if task.is_file():
        data=read_json(task)
        return Path(data['input']), Path(data['reference']) if data.get('reference') else None
    for case in (result.parent/'case',result.parent,result.parent.parent/'case'):
        if (case/'input').is_dir():
            ref=case/'private/reference_parts'
            return case/'input',ref if ref.is_dir() else None
    raise ValueError(f'Не найдены входные детали для {result}. Выберите папку с case/input и result либо запуск из этого приложения.')


def expected_edges(case):
    path=Path(case)/'private/expected_connections.json'
    return read_json(path) if path.is_file() else None


def annotate_edges(case,joints):
    """Only unambiguous two-body joints; hardware groups need a richer schema."""
    truth=read_json(Path(case)/'private/truth.json')
    mapping={row['source_name']:name for name,row in truth.items() if 'source_name' in row}
    if not joints or any(j.get('hardware') or len(j.get('components',[]))!=2 for j in joints): return
    if not all(name in mapping for j in joints for name in j['components']): return
    save_json(Path(case)/'private/expected_connections.json',[[mapping[n] for n in j['components']] for j in joints])


def write_summary(root,config,rows,status,total,started):
    from assembly.reconstruction.assessment import html_page,display
    assessed=[r for r in rows if r.get('assessment')]
    reference=[r for r in assessed if r['assessment']['checks']['reference']['status'] in ('pass','fail')]
    exact=sum(r['assessment']['checks']['reference']['status']=='pass' for r in reference)
    basic=sum(r['assessment']['status']=='basic_checks_passed' for r in assessed)
    summary=dict(schema_version='1.0',status=status,mode=config['mode'],requested=total,processed=len(rows),
        failed=sum(r['status']=='error' for r in rows),assessed=len(assessed),basic_checks_passed=basic,
        basic_pass_rate_all_attempts=basic/len(rows) if rows and config['mode']!='generate' else None,
        reference_evaluated=len(reference),exact_recoveries=exact,
        exact_rate_among_reference_evaluated=exact/len(reference) if reference else None,
        elapsed_seconds=time.monotonic()-started,models=rows)
    save_json(root/'summary.json',summary)
    fields=['model','status','source','installed_parts','requested_parts','search_seconds',
            'mean_position_error_mm','max_position_error_mm','mean_frame_rotation_error_deg',
            'collision_pairs','matches_reference','error']
    with (root/'summary.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,delimiter=';',extrasaction='ignore'); writer.writeheader()
        for row in rows:
            metrics=row.get('assessment',{}).get('metrics',{})
            writer.writerow(dict(row,**metrics))
    body=f'<p>Обработано {len(rows)} из {total}. Ошибок: {summary["failed"]}. Базовые проверки: {basic}/{len(assessed)}. Точный эталон: {exact}/{len(reference)} оценённых.</p>'
    body+='<p class="note">Прохождение базовых проверок не подтверждает механическую фиксацию. Неудачные попытки сохранены. Эталон используется только после поиска.</p>'
    body+='<table><tr><th>Модель</th><th>Результат</th><th>Компоненты</th><th>Поиск, с</th><th>Ошибка центра, мм</th><th>Эталон</th><th>Подробности</th></tr>'
    for row in rows:
        m=row.get('assessment',{}).get('metrics',{})
        link=f'<a href="{quote(row["model"]+"/result/report.html")}">Отчёт</a>' if row.get('assessment') else escape(row.get('error','Подготовлена папка case/input'))
        components=f'{row["components"]} подготовлено' if row.get('status')=='prepared' else f'{m.get("installed_parts","—")}/{m.get("requested_parts","—")}'
        body+='<tr>'+''.join(f'<td>{escape(display(v))}</td>' for v in (row['model'],RESULT_LABELS.get(row['status'],row['status']),
            components,m.get('search_seconds'),m.get('mean_position_error_mm'),row.get('matches_reference')))+f'<td>{link}</td></tr>'
    body+='</table><p><a href="summary.csv">Сводная таблица CSV</a> · <a href="summary.json">Все результаты JSON</a>'
    if (root/'run.log').exists(): body+=' · <a href="run.log">Журнал</a>'
    body+='</p>'
    (root/'report.html').write_text(html_page('Эксперимент CADGen',body),encoding='utf-8')
    return summary


def run_job(config,progress=None):
    if config.get('mode') in STL_MODES:
        from assembly.stl_assembly.workflow import run_job as run_stl
        return run_stl(config,progress)
    from assembly.design.decomposition import DecompositionSettings
    from assembly.reconstruction.__main__ import solve
    from assembly.reconstruction.search import Settings
    from assembly.reconstruction.pipeline import build_case
    from assembly.reconstruction.preparation import prepare,from_assembly,load_inputs
    from assembly.reconstruction.assessment import assess,write_report
    mode=config['mode']
    if mode not in MODES: raise ValueError('Неизвестный режим')
    count=int(config.get('count',5))
    if count<0 or count>10000 or (mode.startswith('generate') and count==0): raise ValueError('Количество: 1–10000; для готовых наборов 0 означает все.')
    if int(config.get('seed',102))<0: raise ValueError('Seed должен быть неотрицательным целым числом')
    settings=Settings(max_seconds=float(config.get('search_seconds',60)),max_states=1000,max_solutions=1,
        max_pair_trials=512,max_pair_evaluations=1000,path_steps=12)
    settings.validate()
    evaluation_seconds=float(config.get('evaluation_seconds',30))
    if not isfinite_positive(evaluation_seconds): raise ValueError('Время оценки должно быть положительным конечным числом')
    root=Path(config['output']).resolve(); root.mkdir(parents=True,exist_ok=True)
    if any(p.name not in ('run_config.json','run.log','cancel.request') for p in root.iterdir()): raise FileExistsError(f'Папка результатов уже содержит данные: {root}')
    save_json(root/'run_config.json',config)
    sources=[('new',None)]*count if mode.startswith('generate') else discover_sources(config['source'],mode)
    if count and not mode.startswith('generate'): sources=sources[:count]
    if not sources: raise ValueError('Не найдено ни одного набора для обработки')
    rows=[]; started=time.monotonic(); total=len(sources)
    def update(index,stage):
        value=dict(processed=index,total=total,stage=stage,elapsed_seconds=time.monotonic()-started)
        save_json(root/'progress.json',value)
        if progress: progress(value)
        print(f'[{index}/{total}] {stage}',flush=True)
    for index,(kind,source) in enumerate(sources):
        if (root/'cancel.request').exists(): break
        name=f'model_{index+1:03d}'; target=root/name; row=dict(model=name,status='running',source=str(source) if source else 'CADGen')
        update(index,f'{name}: подготовка')
        try:
            target.mkdir()
            if kind=='new':
                seed=int(config.get('seed',102))+index
                build_case(target/'generated',seed,connection=config.get('connection','all'),profile=config.get('profile','auto'),
                    config=config.get('generator_config') or None,joint_attempts=1,
                    decomposition=DecompositionSettings(max_depth=int(config.get('max_depth',4)),max_candidates=64,max_operations=1500))
                case=target/'generated/case'; inputs=case/'input'; reference=case/'private/reference_parts'
                annotate_edges(case,read_json(target/'generated/private/generated_joints.json'))
                if mode=='generate':
                    row.update(status='prepared',components=len(load_inputs(inputs)),case=str(case))
                    rows.append(row); write_summary(root,config,rows,'running',total,started); update(index+1,f'{name}: подготовлено'); continue
            elif kind=='assembly':
                meta=read_json(source/'metadata.json')
                if not meta.get('success'): raise ValueError('Исходная сборка не помечена как успешно проверенная')
                case=prepare(from_assembly(source),target/'case',int(config.get('seed',42))+index)
                inputs=case/'input'; reference=case/'private/reference_parts'
                annotate_edges(case,meta.get('joints',[]))
            elif kind=='result': inputs,reference=result_inputs(source); case=inputs.parent
            else:
                inputs=source; case=inputs.parent
                ref=case/'private/reference_parts'; reference=ref if kind=='case' and ref.is_dir() else None
            save_json(target/'task.json',dict(input=str(inputs),reference=str(reference) if reference else None,
                source_result=str(source) if kind=='result' else None))
            result_dir=target/'result'; update(index,f'{name}: '+('проверка сохранённой сборки' if mode=='evaluate' else 'слепая сборка'))
            if mode=='evaluate':
                search=read_json(source/'search.json'); result_dir.mkdir(); save_json(result_dir/'search.json',search)
            else: search=solve(inputs,result_dir,settings)
            update(index,f'{name}: независимая оценка')
            truth_path=case/'private/truth.json'
            truth=read_json(truth_path) if reference and truth_path.is_file() else None
            assessment,evaluation=assess(load_inputs(inputs),search,load_inputs(reference) if reference else None,
                truth=truth,expected_connections=expected_edges(case) if reference else None,max_seconds=evaluation_seconds)
            write_report(assessment,result_dir,evaluation=evaluation)
            row.update(status=assessment['status'],assessment=assessment,
                matches_reference=evaluation.get('matches_reference'),termination=search.get('termination'))
        except Exception as exc:
            row.update(status='error',error=f'{type(exc).__name__}: {exc}')
            save_json(target/'failure.json',row)
            print(row['error'],flush=True)
        rows.append(row); write_summary(root,config,rows,'running',total,started); update(index+1,f'{name}: {RESULT_LABELS.get(row["status"],row["status"])}')
    status='cancelled' if len(rows)<total else 'completed'
    result=write_summary(root,config,rows,status,total,started); update(len(rows),RESULT_LABELS[status])
    return result


def isfinite_positive(value):
    import math
    return math.isfinite(value) and value>0


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(); parser.add_argument('--config',required=True,type=Path)
    args=parser.parse_args(argv); config=read_json(args.config)
    try: run_job(config)
    except Exception as exc:
        save_json(Path(config['output'])/'job_error.json',dict(error=f'{type(exc).__name__}: {exc}'))
        raise


if __name__=='__main__': main()
