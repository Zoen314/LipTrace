"""Local model registry. Model downloads are confined to the separate setup tool."""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HOME = Path("D:/CodexData/LipReader") if Path("D:/").is_dir() else ROOT / "runtime"
HOME = Path(os.environ.get("LIPREADER_HOME") or DEFAULT_HOME).resolve()
MODELS = HOME / "models"
DEMOS = HOME / "demos"
ASSETS = json.loads((ROOT / "assets.json").read_text("utf-8"))
LOCAL_ONLY = {"word_freq.txt", "Qwen3-4B-Instruct-2507-Q5_K_M.gguf"}
CORE = {name: info for name, info in ASSETS.items() if name not in LOCAL_ONLY}


class UserError(Exception):
    """Problem with a useful explanation for the user."""


@lru_cache(maxsize=64)
def _check(path: Path, size: int, modified: int, expected: str) -> bool:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def asset(name: str, verify: bool = True) -> Path:
    info = ASSETS[name]
    path = MODELS / name
    try:
        st = path.stat()
        if st.st_size == info["bytes"] and (
            not verify or _check(path, st.st_size, st.st_mtime_ns, info["sha256"])
        ):
            return path
    except OSError:
        pass
    installer = "安装或修复.cmd --local" if name in LOCAL_ONLY else "安装或修复.cmd"
    raise UserError(f"模型文件 {name} 缺失或校验失败。请运行项目中的“{installer}”。")


def engine_info():
    return json.loads((ROOT / "engine.json").read_text("utf-8"))


def engine_dir():
    return HOME / "engines" / "llama-b12977"


def has_local_model():
    """Cheap availability hint for the settings window. Recheck hashes on use."""
    try:
        return (engine_dir() / "llama.dll").is_file() and all(
            (MODELS / name).stat().st_size == ASSETS[name]["bytes"] for name in LOCAL_ONLY
        )
    except (KeyError, OSError):
        return False


def verify_engine():
    """Only load the exact Windows DLL set matching our by-value C structs."""
    root = engine_dir()
    try:
        files = engine_info()["files"]
        actual = {
            f.relative_to(root).as_posix()
            for folder in (root, root / "cpu")
            for f in folder.glob("*.dll")
        }
        if actual == set(files):
            for rel, digest in files.items():
                path = root / rel
                stat = path.stat()
                if not _check(path, stat.st_size, stat.st_mtime_ns, digest):
                    break
            else:
                return root
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise UserError("本地纠错引擎缺失或校验失败，请运行“安装或修复.cmd --local”。")


def vocabulary(lang: str) -> list[str]:
    if lang == "zh":
        rows = asset("zh_units.txt").read_text("utf-8").splitlines()
        pieces = [r.rsplit(" ", 1) for r in rows if r.strip()]
        if any(int(n) != i for i, (_, n) in enumerate(pieces, 1)):
            raise UserError("普通话字表顺序有误，请重新安装模型。")
        return ["<blank>"] + [piece for piece, _ in pieces] + ["<eos>"]
    if lang == "en":
        return json.loads(asset("en.json").read_text("utf-8"))
    raise UserError("请在普通话和英语中选择一种语言。")
