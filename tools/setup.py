"""Install the pinned runtime and repair missing LipTrace resources on Windows."""

from __future__ import annotations

import importlib.metadata as metadata
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from liptrace.assets import HOME, ROOT

INTERPRETER = HOME / "runtime/Scripts/python.exe"
LOCKFILE = ROOT / "requirements-win.lock"
PY_FLAGS = ["-E", "-s", "-B", "-X", "utf8"]
INSTALLED = "--inside-environment"


def packages_ready():
    for line in LOCKFILE.read_text("utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, version = line.split("==")
        try:
            if metadata.version(name) != version:
                return False
        except metadata.PackageNotFoundError:
            return False
    return True


def start_python(*args, check=True):
    return subprocess.run([str(INTERPRETER), *PY_FLAGS, *args], cwd=ROOT, check=check)


def install_packages():
    uv = shutil.which("uv")
    if uv:
        command = [uv, "pip", "install", "--python", str(INTERPRETER)]
    else:
        start_python("-m", "ensurepip", "--upgrade")
        command = [str(INTERPRETER), *PY_FLAGS, "-m", "pip", "install", "--disable-pip-version-check"]
    for index in ["https://pypi.org/simple", "https://pypi.tuna.tsinghua.edu.cn/simple"]:
        print(f"正在使用 {index} 安装锁定版本。", flush=True)
        result = subprocess.run(
            [*command, "--only-binary", ":all:", "--index-url", index, "-r", str(LOCKFILE)], cwd=ROOT
        )
        if result.returncode == 0:
            return
    raise RuntimeError("依赖安装失败，请检查网络连接和可用磁盘空间。")


def setup():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("本程序需要 Windows 和 64 位 Python 3.12。请核对 Python 安装。")
    if INSTALLED in sys.argv:
        if not packages_ready():
            install_packages()
        else:
            print("依赖版本校验通过。", flush=True)
        return
    print("唇迹 · 安装或修复")
    print(f"运行环境和模型目录为 {HOME}")
    local = "--local" in sys.argv
    size = "5.7" if local else "2.8"
    print(f"首次安装需联网下载约 {size} GB 的模型，另需运行依赖。已有可用文件会保留。", flush=True)
    HOME.mkdir(parents=True, exist_ok=True)
    os.environ["LIPREADER_HOME"] = str(HOME.resolve())
    tmp = HOME / "temp"
    tmp.mkdir(exist_ok=True)
    os.environ.update(
        TEMP=str(tmp),
        TMP=str(tmp),
        UV_CACHE_DIR=str(HOME / "uv-cache"),
        PIP_CACHE_DIR=str(HOME / "pip-cache"),
        UV_HTTP_RETRIES="2",
    )
    if (
        not INTERPRETER.is_file()
        or not INTERPRETER.with_name("pythonw.exe").is_file()
        or start_python(
            "-c",
            "import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix)",
            check=False,
        ).returncode
        != 0
    ):
        print("正在配置独立的 Python 环境。", flush=True)
        subprocess.run([sys.executable, *PY_FLAGS, "-m", "venv", str(HOME / "runtime")], check=True)
    start_python(str(Path(__file__).resolve()), INSTALLED)
    start_python(str(ROOT / "tools/fetch_assets.py"), *(["--local"] if local else []))
    start_python(str(ROOT / "app.py"), "--check")
    print("安装完成。请双击“唇迹.exe”开始使用。")


if __name__ == "__main__":
    try:
        setup()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"安装未完成。{exc}", file=sys.stderr)
        sys.exit(1)
