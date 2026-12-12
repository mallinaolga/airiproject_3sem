"""Open the CADGen workbench. Run this file directly; terminal arguments are optional."""
from pathlib import Path
import os
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
PROJECT=ROOT/'cadgen-students 3'


def main():
    # A file opened from Explorer/VS Code should use the existing CAD environment.
    worker='--job' in sys.argv
    scripts=PROJECT/'.venv-win/Scripts'
    executable=scripts/('python.exe' if worker else 'pythonw.exe')
    if not executable.exists(): executable=scripts/'python.exe'
    if executable.exists() and os.path.normcase(str(executable.resolve()))!=os.path.normcase(str(Path(sys.executable).resolve())):
        command=[str(executable),str(Path(__file__).resolve()),*sys.argv[1:]]
        if worker: return subprocess.call(command,cwd=str(PROJECT))
        subprocess.Popen(command,cwd=str(PROJECT)); return 0
    sys.path.insert(0,str(PROJECT))
    if worker:
        from cadgen.workbench import main as run_worker
        return run_worker(['--config',sys.argv[sys.argv.index('--job')+1]])
    from cadgen.workbench_ui import launch
    launch(PROJECT)
    return 0


if __name__=='__main__':
    try: sys.exit(main())
    except Exception:
        import traceback
        error=traceback.format_exc()
        (ROOT/'launcher_error.log').write_text(error,encoding='utf-8')
        if '--job' in sys.argv: raise
        try:
            import tkinter as tk
            from tkinter import messagebox
            root=tk.Tk(); root.withdraw()
            messagebox.showerror('CADGen: ошибка запуска',error+'\nПодробности: launcher_error.log'); root.destroy()
        except Exception:
            if sys.stderr: print(error,file=sys.stderr)
