"""Explicit installer only. Validate SHA-256 before switching to a new file."""

from __future__ import annotations

import hashlib
import json
import sys
import time
import zipfile
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from liptrace.assets import (
    ASSETS,
    CORE,
    DEMOS,
    HOME,
    MODELS,
    UserError,
    engine_dir,
    engine_info,
    verify_engine,
)
from tools.make_demos import DIGEST, SOURCE, prepare


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def matches(path, expected, size):
    return path.is_file() and path.stat().st_size == size and digest(path) == expected


def sources(url):
    if urlsplit(url).scheme != "https":
        raise ValueError("下载地址必须使用 HTTPS。")
    yield url, False
    if url.startswith("https://huggingface.co/"):
        mirror = url.replace("https://huggingface.co/", "https://hf-mirror.com/", 1)
        yield mirror, False
        yield mirror, True
    yield url, True


def transfer(url, tmp, size, direct):
    opener = build_opener(ProxyHandler({})) if direct else build_opener()
    offset = tmp.stat().st_size if tmp.exists() else 0
    offset = offset if 0 < offset < size else 0
    headers = {"User-Agent": "LipTrace-Setup/1.2", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    print(f"  正在从 {urlsplit(url).hostname} 获取 {tmp.stem}", flush=True)
    with opener.open(Request(url, headers=headers), timeout=35) as response:
        if urlsplit(response.url).scheme != "https":
            raise OSError("下载地址不符合要求。")
        append = response.status == 206 and offset > 0
        if append and not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
            raise OSError("服务器返回的续传范围不正确。")
        if not append:
            offset = 0
        last = time.monotonic()
        with tmp.open("ab" if append else "wb") as f:
            while chunk := response.read(1024 * 512):
                offset += len(chunk)
                if offset > size:
                    raise OSError("服务器返回的文件超过预期大小。")
                f.write(chunk)
                if time.monotonic() - last > 3:
                    print(
                        f"  {offset / size:.0%} · {offset / 1e6:.1f} MB / {size / 1e6:.1f} MB",
                        flush=True,
                    )
                    last = time.monotonic()


def fetch(target, url, expected, size):
    if matches(target, expected, size):
        return False
    target.parent.mkdir(exist_ok=True, parents=True)
    tmp = target.with_name(target.name + ".part")
    last = ""
    for source, direct in sources(url):
        try:
            if not matches(tmp, expected, size):
                transfer(source, tmp, size, direct)
            if not matches(tmp, expected, size):
                if tmp.stat().st_size >= size:
                    tmp.unlink()
                raise OSError("文件不完整或 SHA-256 不一致。")
            tmp.replace(target)
            return True
        except (OSError, EOFError, ValueError, HTTPException) as exc:
            last = str(exc).splitlines()[0][:150] if str(exc) else "网络请求失败。"
            print("  " + last, flush=True)
    raise RuntimeError(f"无法安装 {target.name}，重试时将保留可用的下载进度。{last}")


def examples():
    # Encoders on different CPUs can produce different valid MP4 bytes.
    # The downloaded source GIF is always pinned. Record locally generated hashes.
    stamp = DEMOS / "checksums.json"
    videos = [DEMOS / "zh.mp4", DEMOS / "en.mp4"]
    try:
        info = json.loads(stamp.read_text("utf-8"))
    except (ValueError, OSError):
        info = {
            "zh.mp4": "7859a4b857ad4e6ed560f3d7b181c53d85d7df8206bc6f3da5548e2ced3f447c",
            "en.mp4": "e17bc6c8fc6ed0e27dfc793cb5c26ec6e1ae1d6c76f09c1a22d2a75417b3b8eb",
        }
    if isinstance(info, dict) and all(f.is_file() and digest(f) == info.get(f.name) for f in videos):
        return
    original = HOME / "temp/vsr_1.gif"
    fetch(original, SOURCE, DIGEST, 9_431_104)
    prepare(original)
    stamp.write_text(json.dumps({f.name: digest(f) for f in videos}), "utf-8")


def install_engine():
    try:
        verify_engine()
        return
    except UserError:
        pass
    info = engine_info()
    root = engine_dir()
    archive = HOME / "temp" / info["url"].rsplit("/", 1)[1]
    fetch(archive, info["url"], info["sha256"], info["bytes"])
    root.mkdir(parents=True, exist_ok=True)
    # Extract only known DLLs into fixed paths. Do not run any bundled tools.
    with zipfile.ZipFile(archive) as package, TemporaryDirectory(dir=root.parent) as temp:
        staging = Path(temp)
        members = {Path(item.filename).name: item for item in package.infolist()}
        for rel, checksum in info["files"].items():
            path = staging / rel
            entry = members.get(path.name)
            if entry is None or entry.file_size > 150_000_000:
                raise ValueError("纠错引擎压缩包内容异常。")
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(package.read(entry))
            if digest(path) != checksum:
                raise ValueError("纠错引擎文件校验失败。")
        for rel, checksum in info["files"].items():
            target = root / rel
            if target.is_file() and digest(target) == checksum:
                continue
            target.parent.mkdir(exist_ok=True)
            (staging / rel).replace(target)
    verify_engine()


def main(local=False):
    assets = ASSETS if local else CORE
    for i, (name, item) in enumerate(assets.items(), 1):
        updated = fetch(MODELS / name, item["url"], item["sha256"], item["bytes"])
        print(f"[{i:02}/{len(assets)}] {name} " + ("已修复" if updated else "已校验"), flush=True)
    examples()
    print("样片已校验。")
    if local:
        install_engine()
        print("可选的本地纠错引擎已校验。")


if __name__ == "__main__":
    try:
        main("--local" in sys.argv)
    except (RuntimeError, OSError, ValueError, UserError, zipfile.BadZipFile) as exc:
        print(f"下载未完成。{exc}", file=sys.stderr)
        sys.exit(1)
