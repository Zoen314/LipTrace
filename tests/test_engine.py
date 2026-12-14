"""Offline installation integrity and worker recovery, without a real GPU."""

import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from liptrace import assets, llm
from liptrace.revise import chat
from liptrace.server import Cancelled
from tools import fetch_assets


@pytest.fixture
def local_package(tmp_path, monkeypatch):
    home = tmp_path / "带空格的 目录"
    folder = home / "temp"
    folder.mkdir(parents=True)
    zip_path = folder / "runtime.zip"
    members = {"llama.dll": b"verified library", "cpu/processor.dll": b"cpu"}
    with zipfile.ZipFile(zip_path, "w") as package:
        for name, content in members.items():
            package.writestr("build/" + name, content)
        package.writestr("build/unneeded.exe", b"do not run")
        package.writestr("../stray.dll", b"do not extract")
    info = {
        "url": "https://example.invalid/runtime.zip",
        "bytes": zip_path.stat().st_size,
        "sha256": fetch_assets.digest(zip_path),
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in members.items()},
    }
    for module in assets, fetch_assets:
        monkeypatch.setattr(module, "HOME", home)
        monkeypatch.setattr(module, "engine_info", lambda: info)
    monkeypatch.setattr(fetch_assets, "transfer", lambda *_: pytest.fail("unexpected network"))
    return assets.engine_dir(), info


def test_extract_only_required_files_and_repair(local_package):
    root, _ = local_package
    fetch_assets.install_engine()
    assert assets.verify_engine() == root
    assert {p.name for p in root.parent.rglob("*") if p.is_file()} == {"llama.dll", "processor.dll"}
    before = (root / "llama.dll").stat().st_mtime_ns
    cpu = root / "cpu/processor.dll"
    cpu.write_bytes(b"corrupted")
    with pytest.raises(assets.UserError):
        assets.verify_engine()
    fetch_assets.install_engine()
    assert cpu.read_bytes() == b"cpu"
    assert (root / "llama.dll").stat().st_mtime_ns == before


def test_reject_unknown_libraries_in_search_path(local_package):
    root, _ = local_package
    fetch_assets.install_engine()
    path = root / "cpu/unexpected.dll"
    path.write_bytes(b"local file")
    with pytest.raises(assets.UserError):
        assets.verify_engine()
    assert path.read_bytes() == b"local file"


def test_bad_library_does_not_replace_valid_files(local_package):
    root, info = local_package
    root.mkdir(parents=True)
    target = root / "llama.dll"
    target.write_bytes(b"preserve me")
    info["files"]["cpu/processor.dll"] = "0" * 64
    with pytest.raises(ValueError, match="校验失败"):
        fetch_assets.install_engine()
    assert target.read_bytes() == b"preserve me"
    assert not (root / "cpu/processor.dll").exists()


def test_gpu_failure_retries_same_prompt_only_once_on_cpu(monkeypatch):
    worker = llm.LocalModel(lambda: None)
    streams = [io.BytesIO(), io.BytesIO()]
    worker.backend = "vulkan"
    worker.process = SimpleNamespace(stdin=streams[0])

    def read(_):
        if worker.backend == "vulkan":
            raise llm.Unavailable("runtime")
        return {"answer": "更正。"}

    def cpu():
        assert worker.cpu and worker.backend == "vulkan"
        worker.backend = "cpu"
        worker.process = SimpleNamespace(stdin=streams[1])

    monkeypatch.setattr(worker, "_receive", read)
    monkeypatch.setattr(worker, "_start", cpu)
    monkeypatch.setattr(worker, "close", lambda: None)
    assert worker.complete("更正") == "更正。"
    assert worker.backend == "cpu"
    assert streams[0].getvalue() == streams[1].getvalue()
    assert json.loads(streams[1].getvalue())["prompt"] == "更正"


def test_cpu_failure_does_not_restart_indefinitely(monkeypatch):
    worker = llm.LocalModel(lambda: None, cpu=True)
    worker.backend = "cpu"
    worker.process = SimpleNamespace(stdin=io.BytesIO())
    monkeypatch.setattr(worker, "_start", lambda: pytest.fail("unexpected retry"))
    monkeypatch.setattr(worker, "_receive", lambda _: {})
    with pytest.raises(llm.Unavailable):
        worker.complete("测试")


def test_timeout_is_not_retried_or_misreported_as_missing_model(monkeypatch):
    worker = llm.LocalModel(lambda: None)
    worker.backend = "vulkan"
    worker.process = SimpleNamespace(stdin=io.BytesIO())

    def expired(_):
        raise llm.Unavailable("timeout")

    monkeypatch.setattr(worker, "_start", lambda: pytest.fail("unexpected retry"))
    monkeypatch.setattr(worker, "_receive", expired)
    with pytest.raises(llm.Unavailable, match="timeout"):
        worker.complete("测试")


@pytest.mark.models
def test_native_cpu_worker_can_be_interrupted_after_prompt_write(offline_model):
    pending = False

    def check():
        if pending:
            raise Cancelled

    with pytest.raises(Cancelled), llm.LocalModel(check, cpu=True) as engine:
        process = engine.process
        assert engine.backend == "cpu"
        message = chat("只补标点。", "欢迎来到图书馆")
        reply = engine.complete(message)
        assert reply and "图书馆" in reply
        # Trip cancellation on the next receive, after the write and flush.
        receive = engine._receive

        def cancel_on_receive(timeout):
            nonlocal pending
            pending = True
            return receive(timeout)

        engine._receive = cancel_on_receive
        engine.complete(message)
    assert process.poll() is not None
    assert process.stdin.closed and process.stdout.closed
