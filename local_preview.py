"""Windows local preview launcher; credentials live only in ignored local config."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import importlib
import json
from functools import lru_cache
import msvcrt
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8501"
DATABASE = ROOT / "data" / "local-preview.sqlite3"
STATE = ROOT / ".venv" / "local-preview-state.json"
CONFIG = ROOT / ".local-preview.json"


@lru_cache(maxsize=1)
def find_git():
    """Find an installed Windows Git without relying on an editor's PATH."""
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    candidates = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            candidates.append(Path(base) / "Git" / "cmd" / "git.exe")
    candidates.append(local / "Programs" / "Git" / "cmd" / "git.exe")
    desktop = local / "GitHubDesktop"
    if desktop.is_dir():
        versions = sorted(desktop.glob("app-*"), key=lambda path: tuple(
            int(part) if part.isdigit() else 0 for part in path.name[4:].split(".")
        ), reverse=True)
        candidates.extend(version / "resources" / "app" / "git" / "cmd" / "git.exe"
                          for version in versions)
    on_path = shutil.which("git")
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        # Editor-managed runtimes must not become a prerequisite for double-click.
        if "codex-runtimes" in str(candidate).lower() or not candidate.is_file():
            continue
        try:
            subprocess.check_output([str(candidate), "--version"], stderr=subprocess.PIPE,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.CalledProcessError):
            continue
        return candidate
    raise RuntimeError("未找到独立安装的 Git。请安装 Git for Windows 或 GitHub Desktop 后重试；无需打开 Codex。")


def git(*args):
    try:
        return subprocess.check_output(
            [str(find_git()), "-C", str(ROOT), *args], text=True, encoding="utf-8",
            errors="replace", stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW,
        ).strip()
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Git 检查失败：" + (exc.stderr or "").strip()) from exc



def check_config_ignored():
    """Refuse to read/write a credential file that could be committed."""
    command = [str(find_git()), "-C", str(ROOT)]
    tracked = subprocess.run(command + ["ls-files", "--error-unmatch", "--", CONFIG.name],
                             capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    ignored = subprocess.run(command + ["check-ignore", "--quiet", "--no-index", "--", CONFIG.name],
                             capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if tracked.returncode != 1 or ignored.returncode != 0:
        raise RuntimeError("本地凭据文件必须未被 Git 跟踪，且已加入 .gitignore；已停止读取和写入。")


def valid_local_code(code):
    return isinstance(code, str) and len(code) >= 12 and not any(ord(c) < 32 or ord(c) == 127 for c in code)


def configure_local_code():
    check_config_ignored()
    print("首次配置或重新配置本地访问码：支持 Ctrl+V 或右键粘贴后按 Enter。")
    print("输入会在本机窗口显示，并以明文保存在 Git 忽略的 .local-preview.json；不要分享此文件。")
    while True:
        try:
            code = input("请设置至少12位的本地访问码：").strip()
        except EOFError:
            raise RuntimeError("未收到配置输入。请双击 start-local.bat，在普通 CMD 窗口粘贴访问码后按 Enter。") from None
        if valid_local_code(code):
            break
        print("未读取到至少12位的有效文本。请重新粘贴完整内容，不要只输入快捷键控制字符。")
    temporary = CONFIG.with_name(CONFIG.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as output:
            json.dump({"version": 1, "access_code": code}, output, ensure_ascii=False, indent=2)
        temporary.replace(CONFIG)
    finally:
        if temporary.exists():
            temporary.unlink()
    print("本地访问码配置已保存，后续启动无需再次输入。")
    return code


def load_local_code():
    check_config_ignored()
    if not CONFIG.exists():
        print("未找到本地访问码配置，将进行首次配置。")
        return configure_local_code()
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise RuntimeError("无法读取本地凭据文件，请先关闭服务，再执行 start-local.bat --configure 重新配置。") from None
    if not isinstance(data, dict) or data.get("version") != 1 or not valid_local_code(data.get("access_code")):
        raise RuntimeError("本地访问码配置无效，请先关闭服务，再执行 start-local.bat --configure 重新配置。")
    print("已读取本地访问码配置。")
    return data["access_code"]

def process_identity(pid):
    """Read Windows creation time to reject a stale or reused process ID."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return None
    try:
        status = wintypes.DWORD()
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(status)) or status.value != 259:
            return None
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def healthy():
    try:
        # Never send localhost health checks through an inherited network proxy.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(URL + "/_stcore/health", timeout=2) as response:
            return response.status == 200 and response.read().strip() == b"ok"
    except OSError:
        return False


def launch(no_browser=False, configure=False):
    print("项目目录：", ROOT)
    if Path(git("rev-parse", "--show-toplevel")).resolve() != ROOT:
        raise RuntimeError("脚本必须位于本项目 Git 根目录。")
    branch = git("branch", "--show-current")
    if branch != "dev-v5":
        raise RuntimeError(f"当前分支为 {branch or '分离 HEAD'}，仅允许 dev-v5；不会自动切换。")
    print("Git 程序：", find_git())
    print("当前分支：dev-v5")
    print(git("status", "--short", "--branch"))
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file() or Path(sys.executable).resolve() != python.resolve():
        raise RuntimeError("必须使用现有 .venv Python；未安装任何依赖。")
    print("虚拟环境 Python：", python)
    print("基础 Python：", sys.base_prefix)
    if not Path(sys.base_prefix).is_relative_to(ROOT):
        raise RuntimeError("虚拟环境仍引用项目外的基础 Python，请检查 .venv/pyvenv.cfg。")
    if not (ROOT / "app.py").is_file():
        raise RuntimeError("项目缺少 app.py。")

    # The OS releases this byte lock even if a launcher window is closed.
    with (ROOT / ".venv" / "local-preview.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("另一个启动窗口正在工作，请在该窗口完成输入或稍后重试。") from exc
        try:
            state = {}
            try:
                state = json.loads(STATE.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                pass
            identity = process_identity(state["pid"]) if isinstance(state.get("pid"), int) else None
            if identity is not None and identity == state.get("identity") and state.get("database") == str(DATABASE):
                if configure:
                    raise RuntimeError("请先关闭当前本地服务，再运行 start-local.bat --configure，避免运行中的网页仍使用旧访问码。")
                if not healthy():
                    raise RuntimeError("本项目服务进程仍在，但健康检查未通过；未重复启动，请查看 .venv 中的日志。")
                print("已有本项目本地服务，直接复用。进程 ID：", state["pid"])
            else:
                with socket.socket() as probe:
                    occupied = probe.connect_ex(("127.0.0.1", 8501)) == 0
                if occupied:
                    raise RuntimeError("8501 端口已被其他或非本脚本启动的服务占用；请先确认原服务，本脚本不会结束其他进程。")
                for name in ("streamlit", "openpyxl", "psycopg"):
                    importlib.import_module(name)
                if configure:configure_local_code()  # Optional legacy config maintenance.
                env = dict(os.environ)
                env.update(VUI_ENV="development", VUI_STORAGE="sqlite",
                           VUI_DB_PATH=str(DATABASE), VUI_LOCAL_NO_AUTH="1",
                           PYTHONDONTWRITEBYTECODE="1")
                for key in ("DATABASE_URL", "VUI_ACCESS_CODE", "PYTHONHOME", "PYTHONPATH"):
                    env.pop(key, None)
                with (ROOT / ".venv" / "streamlit-preview.stdout.log").open("ab") as out, (
                    ROOT / ".venv" / "streamlit-preview.stderr.log"
                ).open("ab") as err:
                    server = subprocess.Popen(
                        [str(python), "-B", "-X", "utf8", "-m", "streamlit", "run", str(ROOT / "app.py"),
                         "--server.address=127.0.0.1", "--server.port=8501", "--server.headless=true"],
                        cwd=ROOT, env=env, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True,
                    )
                del env
                identity = process_identity(server.pid)
                if identity is None:
                    raise RuntimeError("服务启动后立即退出，请查看 .venv 中的预览日志。")
                # Never persist the access code or the child's environment.
                STATE.write_text(json.dumps(dict(pid=server.pid, identity=identity,
                                                database=str(DATABASE), auth_mode="local-no-auth"), indent=2), encoding="utf-8")
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        break
                    if healthy():
                        print("启动成功。进程 ID：", server.pid)
                        break
                    time.sleep(0.5)
                else:
                    raise RuntimeError("启动健康检查超时，请查看 .venv 中的预览日志。")
                if server.poll() is not None:
                    raise RuntimeError("服务启动失败，请查看 .venv 中的预览日志。")
            print("本地 SQLite：", DATABASE)
            print("本地网页：", URL)
            print("本地预览免访问码，打开网页即可使用；仅监听127.0.0.1。")
            print("服务在后台运行，关闭网页不会停止服务。")
            if not no_browser:
                if not webbrowser.open(URL):
                    print("浏览器未自动打开，请手动访问上述地址。")
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    parser = argparse.ArgumentParser(description="启动 dev-v5 本地 Streamlit 预览")
    parser.add_argument("--no-browser", action="store_true", help="验证时不打开浏览器")
    parser.add_argument("--no-pause", action="store_true", help="验证时不等待按键")
    parser.add_argument("--configure", action="store_true", help="重新配置本地访问码（需先关闭服务）")
    args = parser.parse_args()
    result = 0
    try:
        launch(args.no_browser, args.configure)
    except (Exception, KeyboardInterrupt) as exc:
        print("启动失败：", str(exc) or "用户取消输入")
        result = 1
    if result and not args.no_pause:
        try:
            input("按 Enter 关闭启动窗口……")
        except (EOFError, KeyboardInterrupt):
            pass
    return result


if __name__ == "__main__":
    raise SystemExit(main())
