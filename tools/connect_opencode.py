"""Open the installed OpenCode login UI in the same profile used by Arena."""
import shutil
import subprocess
import sys

from run_deepseek import TOOLS, environment


def main():
    local = TOOLS / "node_modules/@opencode/cli/bin/opencode.exe"
    cli = str(local) if local.is_file() else shutil.which("opencode")
    if not cli:
        raise SystemExit("OpenCode CLI не найден.")
    env = environment()
    if env.get("OPENCODE_API_KEY"):
        raise SystemExit("В окружении задан OPENCODE_API_KEY. Проверьте его перед сменой профиля.")
    if sys.argv[1:] == ["--check"]:
        return subprocess.call([cli, "auth", "login", "--help"], env=env)
    print("Вход в OpenCode для AIRI Arena. Вход может заменить текущее подключение.")
    print("Для личного доступа выберите Personal. Для отмены нажмите Ctrl+C.")
    print("Не передавайте ключ в чат или командную строку.")
    return subprocess.call([cli, "auth", "login", "opencode", "--standalone"], env=env)


if __name__ == "__main__":
    raise SystemExit(main())
