"""Windows desktop entry point for the private, local LipTrace workbench."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import secrets
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path


def show_error(text):
    if os.name == "nt" and sys.stderr is None:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, text, "唇迹 · 启动提示", 0x10)
    else:
        print(text, file=sys.stderr)


def open_window(url):
    if os.name == "nt":
        for key, path in (
            ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
            ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
        ):
            browser = Path(os.environ.get(key, "")) / path
            if browser.is_file():
                try:
                    subprocess.Popen(
                        [str(browser), "--app=" + url, "--window-size=1280,850"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        env={k: v for k, v in os.environ.items() if k.upper() != "DEEPSEEK_API_KEY"},
                    )
                    return
                except OSError:
                    pass
    if not webbrowser.open(url, new=1):
        raise RuntimeError("没有找到可用浏览器。请安装 Edge 或 Chrome。")


def self_test(url):
    """Exercise real UI routing, local models and the installed video decoder."""
    import json
    from urllib.request import ProxyHandler, build_opener

    from liptrace.assets import CORE, DEMOS, asset
    from liptrace.deepseek import MODEL, request_for
    from liptrace.network import model
    from liptrace.news import news_model
    from liptrace.prior import CharPrior
    from liptrace.video import opened, oriented
    from liptrace.vision import tracker

    opener = build_opener(ProxyHandler({}))
    with opener.open(url, timeout=10) as response:
        page = response.read()
        if not all(field in page for field in (b'id="openFile"', b'id="openLink"', b'id="videoLink"')):
            raise RuntimeError("无法打开本地界面。")
    with opener.open(url + "status", timeout=10) as response:
        info = json.load(response)
        if info["demos"] != ["zh", "en"]:
            raise RuntimeError("未找到两段演示视频。")
    for name in CORE:
        asset(name)
    for lang in ("zh", "en"):
        with (DEMOS / (lang + ".mp4")).open("rb") as f, opened(f) as (container, track):
            if container.streams.audio or not any(
                tracker().observe(oriented(frame)) is not None
                for i, frame in enumerate(container.decode(track))
                if i % 10 == 0
            ):
                raise RuntimeError("本地静音样片或人脸定位模型异常。")
        model(lang)
    CharPrior(news_model().pieces)
    # Installation and routine self-tests never send a prompt or consume funds.
    sample = [{"raw_text": "欢迎来到图书馆", "alternatives": []}]
    if request_for(sample, "zh")["model"] != MODEL:
        raise RuntimeError("在线纠错配置异常。")
    if sys.stdout:
        state = "已配置" if info["deepseek"]["source"] else "待设置"
        print(f"自检通过。静音样片、嘴部定位和中英文识别均可用。DeepSeek 密钥{state}，自检未联网。")


async def serve(quiet=False, port=0, check=False):
    import uvicorn

    from liptrace.server import Workspace, create_app

    state = Workspace()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        token = secrets.token_urlsafe(24)
        url = f"http://{host}/{token}/"
        app = create_app(host, token, state)
        config = uvicorn.Config(
            app,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            log_level="warning",
            lifespan="off",
            timeout_keep_alive=5,
        )
        server = uvicorn.Server(config)
        runner = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            if runner.done():
                await runner
                raise RuntimeError("无法启动本地服务。")
            await asyncio.sleep(0.03)
        try:
            if check:
                await asyncio.to_thread(self_test, url)
                return
            if sys.stdout:
                print(url, flush=True)
            if not quiet:
                open_window(url)
            while not runner.done() and not server.should_exit:
                await asyncio.sleep(1)
                # A reload immediately cancels the short exit grace period.
                timeout = 12 if state.leaving else 600
                if state.active is None and time.monotonic() - state.last_seen > timeout:
                    break
        finally:
            server.should_exit = True
            await runner


def main():
    p = argparse.ArgumentParser(description="唇迹 · 本地唇语识别")
    p.add_argument("--no-browser", action="store_true", help="仅打印当前会话的本机地址")
    p.add_argument("--check", action="store_true", help="检查本地服务、模型和样片后退出")
    p.add_argument("--port", type=int, default=0, help="指定回环端口，默认自动分配")
    args = p.parse_args()
    if not sys.stderr:
        logging.disable(logging.CRITICAL)
    asyncio.run(serve(args.no_browser, args.port, args.check))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        if "--check" not in sys.argv:
            show_error(f"本地程序启动失败。请运行“安装或修复.cmd”后重试。\n{e}")
        raise
