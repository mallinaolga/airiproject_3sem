"""Small standard-library desktop front end; CAD work stays in a child process."""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog,messagebox,ttk
import webbrowser

MODES={
    'Сгенерировать и разделить модели':'generate',
    'Сгенерировать → разделить → слепая сборка → оценка':'generate_and_assemble',
    'Слепая сборка готовых компонентов':'assemble',
    'Оценить сохранённые результаты':'evaluate',
    'STL: собрать компоненты по заданному эталону':'stl_reference',
    'STL: собрать по эталону с лишними деталями':'stl_reference_with_extras',
}
CONNECTIONS={'Разные типы (весь штатный каталог)':'all','Автоматический выбор':'auto',
    'Профильные пазы':'groove','Шип–гнездо':'mortise_tenon','Ласточкин хвост':'dovetail',
    'Болт и гайка':'bolted','Байонет':'bayonet','Защёлка':'snap_fit',
    'Штифт':'pinned','Продольный паз с упором':'tongue_groove_stop','Резьбовая модель':'threaded'}


class Workbench:
    def __init__(self,root,project):
        self.root=root; self.project=Path(project); self.process=None; self.output=None; self.log_stream=None; self.log_offset=0
        root.title('CADGen — генерация, сборка и проверка'); root.geometry('1050x870'); root.minsize(850,780)
        ttk.Style(root).configure('TLabel',font=('Segoe UI',10))
        frame=ttk.Frame(root,padding=20); frame.pack(fill='both',expand=True); frame.columnconfigure(1,weight=1)
        ttk.Label(frame,text='CADGen: запуск экспериментов',font=('Segoe UI',18,'bold')).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,14))
        self.mode=tk.StringVar(value=list(MODES)[1]); self.count=tk.StringVar(value='5'); self.seed=tk.StringVar(value='102')
        self.source=tk.StringVar(value=str(self.project/'data/examples/hard_not_all/results'))
        self.destination=tk.StringVar(value=str(self.project/'runs')); self.connection=tk.StringVar(value=list(CONNECTIONS)[0])
        self.depth=tk.StringVar(value='4'); self.seconds=tk.StringVar(value='60'); self.eval_seconds=tk.StringVar(value='30'); self.config=tk.StringVar()
        self.reference=tk.StringVar(); self.stl_tolerance=tk.StringVar(value='0')
        ttk.Label(frame,text='Что выполнить').grid(row=1,column=0,sticky='w')
        self.mode_box=ttk.Combobox(frame,textvariable=self.mode,values=list(MODES),state='readonly',width=65)
        self.mode_box.grid(row=1,column=1,columnspan=2,sticky='ew',pady=5); self.mode_box.bind('<<ComboboxSelected>>',self.mode_changed)
        self.hint=tk.StringVar(); ttk.Label(frame,textvariable=self.hint,wraplength=950,foreground='#415574').grid(row=2,column=0,columnspan=3,sticky='w',pady=(2,10))
        self.count_entry=self.entry(frame,3,'Количество исходных моделей / наборов',self.count)
        self.seed_entry=self.entry(frame,4,'Начальный seed',self.seed)
        self.source_entry=self.entry(frame,5,'Папка готовых деталей / результатов',self.source,lambda:self.choose_dir(self.source))
        self.entry(frame,6,'Папка для новых запусков',self.destination,lambda:self.choose_dir(self.destination))
        ttk.Label(frame,text='Соединения при генерации').grid(row=7,column=0,sticky='w')
        self.connection_box=ttk.Combobox(frame,textvariable=self.connection,values=list(CONNECTIONS),state='readonly')
        self.connection_box.grid(row=7,column=1,columnspan=2,sticky='ew',pady=5)
        self.depth_entry=self.entry(frame,8,'Глубина разбиения (максимум)',self.depth)
        self.entry(frame,9,'Лимит поиска на одну сборку, с',self.seconds)
        self.eval_entry=self.entry(frame,10,'Бюджет сравнения с эталоном, с',self.eval_seconds)
        self.config_entry=self.entry(frame,11,'Конфигурация CADGen, необязательно',self.config,self.choose_config)
        self.reference_entry=self.entry(frame,12,'Собранный эталон STL',self.reference,self.choose_reference)
        self.tolerance_entry=self.entry(frame,13,'Допуск STL (0 = автоматически)',self.stl_tolerance)
        self.general_note=tk.StringVar()
        ttk.Label(frame,textvariable=self.general_note,wraplength=950,foreground='#415574').grid(row=14,column=0,columnspan=3,sticky='w',pady=10)
        buttons=ttk.Frame(frame); buttons.grid(row=15,column=0,columnspan=3,sticky='ew',pady=6)
        self.start_button=ttk.Button(buttons,text='Запустить',command=self.start); self.start_button.pack(side='left',padx=(0,10))
        self.stop_button=ttk.Button(buttons,text='Остановить после текущей модели',command=self.stop,state='disabled'); self.stop_button.pack(side='left',padx=(0,10))
        ttk.Button(buttons,text='Открыть отчёт',command=self.open_report).pack(side='left',padx=(0,10))
        ttk.Button(buttons,text='Открыть папку',command=self.open_folder).pack(side='left')
        self.status=tk.StringVar(value='Готово к запуску'); ttk.Label(frame,textvariable=self.status,wraplength=950).grid(row=16,column=0,columnspan=3,sticky='w',pady=5)
        self.bar=ttk.Progressbar(frame,mode='determinate'); self.bar.grid(row=17,column=0,columnspan=3,sticky='ew',pady=4)
        self.log=tk.Text(frame,height=8,font=('Consolas',9),wrap='word',state='disabled')
        self.log.grid(row=18,column=0,columnspan=3,sticky='nsew',pady=(8,0)); frame.rowconfigure(18,weight=1)
        self.mode_changed(); root.protocol('WM_DELETE_WINDOW',self.close); root.after(500,self.poll)

    def entry(self,frame,row,label,variable,command=None):
        ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',padx=(0,15))
        entry=ttk.Entry(frame,textvariable=variable); entry.grid(row=row,column=1,columnspan=1 if command else 2,sticky='ew',pady=4)
        if command: ttk.Button(frame,text='Выбрать…',command=command).grid(row=row,column=2,padx=(8,0))
        return entry

    def mode_changed(self,event=None):
        generating=MODES[self.mode.get()].startswith('generate')
        stl=MODES[self.mode.get()].startswith('stl_')
        self.source_entry.configure(state='disabled' if generating else 'normal')
        self.connection_box.configure(state='readonly' if generating else 'disabled')
        for widget in (self.count_entry,self.seed_entry,self.depth_entry,self.eval_entry,self.config_entry): widget.configure(state='disabled' if stl else 'normal')
        for widget in (self.reference_entry,self.tolerance_entry): widget.configure(state='normal' if stl else 'disabled')
        if stl: self.count.set('1')
        self.stop_button.configure(text='Остановить поиск STL' if stl else 'Остановить после текущей модели')
        self.general_note.set('STL: эталон участвует в поиске сразу. Выберите папку компонентов и собранный STL. Масштаб должен совпадать.\n'
            'Положения ищутся по координатам; порядок — обратным разбором. Пока проверяются линейные жёсткие движения.\n'
            'Допуск задаётся в единицах STL. 0 = выбор относительно размера эталона.' if stl else
            'Количество относится к исходным моделям. Число частей выбирает прежний алгоритм разбиения.\n'
            'Генерация включает подготовку соединений; неудачные попытки сохраняются. Для готовых наборов 0 = все.\n'
            'Режим «разные типы» разрешает весь штатный каталог, но не гарантирует присутствие каждого типа.')
        hints={'generate':'Создать новые модели, разделить и подготовить компоненты. Слепая сборка не запускается.',
            'generate_and_assemble':'Полный цикл. Эталон хранится отдельно и открывается только после слепой сборки.',
            'assemble':'Выберите case/input, папку набора моделей, проверенную сборку с metadata.json или папку отдельных STEP. Без эталона точность будет «не проверена».',
            'evaluate':'Повторить оценку сохранённых search.json. Папки case/input должны быть доступны. Сборка заново не запускается.',
            'stl_reference':'Собранный STL-эталон и разбросанные STL-компоненты. Результат сохраняется в координатах эталона.',
            'stl_reference_with_extras':'Выберите эталон и все STL-компоненты. Программа определит нужные детали и положит лишние рядом со сборкой.'}
        self.hint.set(hints[MODES[self.mode.get()]])

    def choose_dir(self,variable):
        path=filedialog.askdirectory(initialdir=variable.get() or str(self.project))
        if path: variable.set(path)

    def choose_config(self):
        path=filedialog.askopenfilename(initialdir=str(self.project/'configs'),filetypes=[('Конфигурация Python','*.py')])
        if path: self.config.set(path)

    def choose_reference(self):
        path=filedialog.askopenfilename(initialdir=self.source.get() or str(self.project),filetypes=[('Собранный эталон STL','*.stl')])
        if path: self.reference.set(path)

    def start(self):
        try:
            mode=MODES[self.mode.get()]; stl=mode.startswith('stl_')
            count=1 if stl else int(self.count.get()); seed=0 if stl else int(self.seed.get()); depth=4 if stl else int(self.depth.get())
            seconds=float(self.seconds.get()); evaluation=30. if stl else float(self.eval_seconds.get())
            import math
            if count<0 or count>10000 or (mode.startswith('generate') and count==0): raise ValueError('Укажите 1–10000 моделей; 0 допустим только для готовых наборов.')
            if depth<1 or depth>12: raise ValueError('Глубина разбиения: 1–12.')
            if seed<0: raise ValueError('Seed должен быть неотрицательным целым числом.')
            if not all(math.isfinite(v) and v>0 for v in (seconds,evaluation)): raise ValueError('Лимиты времени должны быть положительными числами.')
            if not mode.startswith('generate') and not Path(self.source.get()).is_dir(): raise ValueError('Выберите существующую папку исходных данных.')
            if not stl and self.config.get() and not Path(self.config.get()).is_file(): raise ValueError('Файл конфигурации не найден.')
            if stl and (not Path(self.reference.get()).is_file() or Path(self.reference.get()).suffix.lower()!='.stl'):
                raise ValueError('Выберите собранный STL-эталон.')
            if stl and (not math.isfinite(float(self.stl_tolerance.get())) or float(self.stl_tolerance.get())<0): raise ValueError('Допуск STL: 0 либо положительное число.')
            if not self.destination.get().strip(): raise ValueError('Выберите папку результатов.')
            output=Path(self.destination.get()).expanduser().resolve()/datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')
            output.mkdir(parents=True)
            config=dict(mode=mode,count=count,seed=seed,max_depth=depth,search_seconds=seconds,evaluation_seconds=evaluation,
                source=str(Path(self.source.get()).expanduser().resolve()),output=str(output),connection=CONNECTIONS[self.connection.get()],
                generator_config=self.config.get() or None)
            if stl: config.update(reference_stl=str(Path(self.reference.get()).resolve()),stl_tolerance=float(self.stl_tolerance.get()))
            config_path=output/'run_config.json'; config_path.write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
            self.log_stream=(output/'run.log').open('w',encoding='utf-8'); self.log_offset=0
            executable=Path(sys.executable).with_name('python.exe')
            if not executable.exists(): executable=Path(sys.executable)
            env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
            self.process=subprocess.Popen([str(executable),'-m','assembly.workbench','--config',str(config_path)],cwd=str(self.project),
                stdout=self.log_stream,stderr=subprocess.STDOUT,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.output=output; self.start_button.configure(state='disabled'); self.stop_button.configure(state='normal')
            self.status.set('Запуск…'); self.bar.configure(value=0,maximum=count or 1)
            self.log.configure(state='normal'); self.log.delete('1.0','end'); self.log.configure(state='disabled')
        except Exception as exc:
            if self.log_stream: self.log_stream.close(); self.log_stream=None
            messagebox.showerror('Не удалось запустить',str(exc))

    def stop(self):
        if self.output and self.process and self.process.poll() is None:
            (self.output/'cancel.request').touch(); self.stop_button.configure(state='disabled')
            self.status.set('Остановка поиска STL. Найденные положения будут сохранены.' if MODES[self.mode.get()].startswith('stl_') else 'Остановка после текущей модели. Уже полученные результаты сохраняются.')

    def poll(self):
        if self.process:
            try:
                path=self.output/'progress.json'
                if path.exists():
                    progress=json.loads(path.read_text(encoding='utf-8'))
                    self.bar.configure(maximum=progress['total'],value=progress['processed'])
                    self.status.set(f'{progress["processed"]}/{progress["total"]}: {progress["stage"]}')
                path=self.output/'run.log'
                with path.open('r',encoding='utf-8',errors='replace') as stream:
                    stream.seek(self.log_offset); chunk=stream.read(); self.log_offset=stream.tell()
                if chunk:
                    self.log.configure(state='normal'); self.log.insert('end',chunk); self.log.see('end'); self.log.configure(state='disabled')
            except (OSError,ValueError): pass
            code=self.process.poll()
            if code is not None:
                if self.log_stream: self.log_stream.close(); self.log_stream=None
                self.process=None; self.start_button.configure(state='normal'); self.stop_button.configure(state='disabled')
                if code:
                    self.status.set('Запуск завершился с ошибкой. Подробности — в журнале и папке результатов.')
                    messagebox.showerror('Ошибка задания','Посмотрите журнал в нижней части окна. Результаты сохранены в '+str(self.output))
                else:
                    summary=json.loads((self.output/'summary.json').read_text(encoding='utf-8'))
                    state='Остановлено' if summary['status']=='cancelled' else 'Завершено'
                    self.status.set(f'{state}: {summary["processed"]}/{summary["requested"]}; ошибок: {summary["failed"]}. Нажмите «Открыть отчёт».')
                    if summary.get('warnings'): self.status.set(self.status.get()+' Порядок установки требует проверки.')
        self.root.after(500,self.poll)

    def open_report(self):
        path=self.output/'report.html' if self.output else None
        if not path or not path.exists():
            selected=filedialog.askopenfilename(initialdir=self.destination.get(),filetypes=[('Отчёт HTML','*.html')])
            if not selected: return
            path=Path(selected)
        webbrowser.open(path.resolve().as_uri())

    def open_folder(self):
        path=self.output or Path(self.destination.get())
        if path.exists():
            if hasattr(os,'startfile'): os.startfile(str(path))
            else: webbrowser.open(path.resolve().as_uri())

    def close(self):
        if self.process and self.process.poll() is None:
            if not messagebox.askyesno('Задание выполняется','Закрыть окно? Текущий запуск продолжится в фоне; результаты останутся в выбранной папке.'): return
        if self.log_stream: self.log_stream.close()
        self.root.destroy()


def launch(project):
    root=tk.Tk(); Workbench(root,project); root.mainloop()
