# AIRI · Сборка деталей и сравнение агентов

Проект генерирует CAD-модели, делит их на компоненты с соединениями и проверяет обратную сборку. Для STL в одной системе координат можно сравнить штатный алгоритм Python и действия разных моделей. Для STEP есть отдельный поиск без собранного эталона.

[Отчёт первого сравнения моделей](docs/PILOT_2026-12-14.md) · [Инструкция для агентов](docs/HARNESS.md)

## AIRI Arena

[Запустить Арену.cmd](Запустить%20Арену.cmd) открывает локальное сравнение STL в браузере. [Инструкция для Арены](docs/ARENA.md) описывает установку, запуск агентов и 3D-просмотр.

## Начать в VS Code

Откройте корень репозитория, где лежат `main.py` и `pyproject.toml`. На настроенном компьютере это `D:\airi_pr\airiproject_3sem`. Выберите интерпретатор `.venv\Scripts\python.exe`.

| Что хочется сделать | Что открыть | Где смотреть результат |
|---|---|---|
| Сгенерировать и разделить модели, собрать, оценить | [main.py](main.py) → Run Python File или двойной щелчок по [Запустить CADGen.cmd](Запустить%20CADGen.cmd) | `runs/run_…/report.html` |
| Посмотреть сборку с лишней деталью | В окне выбрать «STL: собрать по эталону с лишними деталями», указать `data/demo/extras/reference.stl` и папку `data/demo/extras/inputs` | В каталоге результата открыть `report.html`, затем `trajectories/index.html` |
| [Локальная Qwen](docs/LOCAL_QWEN.md) и Python без облака | [Запустить Qwen.cmd](Запустить%20Qwen.cmd) или [run_qwen.py](run_qwen.py) | `runs/qwen/<запуск>/comparison/submissions.html` и `report.html` |
| Сравнить Python и Assembly Agent через DeepSeek | [run_deepseek.py](run_deepseek.py) | `runs/deepseek/comparison/report.html` |
| Сравнить несколько бесплатных моделей | [compare_models.py](compare_models.py) | `runs/models_pilot/index.html`, статусы и логи рядом |

Последние два запуска отправляют запросы в OpenCode. Для них нужны CLI, доступ к выбранным моделям и локальные данные. В [руководстве по харнессу](docs/HARNESS.md) описаны подключение, смена выборки, ограничения и метрики. Для демопримера в окне авторизация не нужна.

## Карта проекта

| Каталог | Ответственность |
|---|---|
| [cadgen/](cadgen/) | Базовый генератор CADQuery. Геометрические операции, эскизы, фабрики деталей и CLI. [Описание генератора](docs/CADGEN.md) |
| [assembly/design/](assembly/design/) | Подготовка модели, сечения, разбиение, сборка и проверка соединений. Начало работы в `assembly_generator.py` и `auto_assembly.py` |
| [assembly/joints/](assembly/joints/) | Пазы, отверстия, болты, гайки, штифты, резьба, защёлка, байонет. [Справочник размеров](docs/JOINT_DIMENSIONS.md) |
| [assembly/constructive/](assembly/constructive/) | Разбиение по истории построения, контрольные формы и диагностика |
| [assembly/reconstruction/](assembly/reconstruction/) | [Слепая сборка STEP](docs/ASSEMBLY_RECONSTRUCTION.md). Признаки, пары, проверка посадки, поиск порядка, оценка и экспорт |
| [assembly/stl_assembly/](assembly/stl_assembly/) | [Сборка по эталону STL](docs/STL_ASSEMBLY.md). Положение деталей, выбор подмножества, проверка и траектории |
| [assembly/harness/](assembly/harness/) | Данные, агенты, общий проверяющий и сравнительные отчёты |
| [assembly/workbench_ui.py](assembly/workbench_ui.py) и [workbench.py](assembly/workbench.py) | [Окно](docs/WORKBENCH.md) и выполнение локальных заданий |
| [data/](data/README.md) | Демонстрационные STL, манифесты с контрольными суммами, локальные задания и старые примеры CAD |
| [tests/](tests/README.md) | Автотесты по подсистемам и отдельные диагностические сценарии |
| [tools/](tools/) | Импорт архива и пакетная генерация Windows |
| [configs/](configs/) | Настройки генерации, список моделей и пример промпта |
| [docs/](docs/) | Руководства и описания предыдущих экспериментов |
| `runs/` | Локальные результаты, логи и временные файлы. В Git не входят |

После переноса запускайте команды из корня. Например, вместо `python -m cadgen.harness` используйте `python -m assembly.harness`. Старые отчёты в `data/examples` могут ссылаться на расположение исходников в момент эксперимента.

## Установка на другом компьютере

В Windows с Python 3.11 выполните в PowerShell из корня проекта.

```powershell
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -e ".[stl,test]"
& $py -m assembly.harness run --solver python --manifest data/manifests/demo.json --out runs/demo
& $py -m pytest -q tests/harness
```

Откройте `runs/demo/report.html`. Для повторного запуска используйте новый каталог или `--resume` с прежними настройками. Чтобы получить геометрические файлы и анимацию, запустите окно либо отдельный решатель.

```powershell
& $py -m assembly.stl_assembly --reference data/demo/extras/reference.stl --parts data/demo/extras/inputs --allow-extras --output runs/demo_stl
```

Файл `assembled.stl` содержит только установленные детали, `assembled_with_extras.stl` также показывает оставшиеся компоненты. Проверка траекторий использует дискретные положения, поэтому не гарантирует проходимость каждого промежуточного положения.
