"""Ephemeral loopback UI. One cancellable job at a time, no user files on disk."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import threading
import time
from contextlib import suppress

from starlette.applications import Starlette
from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from . import deepseek, links, meaning
from .assets import DEMOS, ROOT, UserError, has_local_model
from .budget import Budget, BudgetError
from .choices import from_header
from .credentials import KeyStore, validate_key
from .llm import Unavailable
from .video import MAX_BYTES, Segment, preview


class Cancelled(Exception):
    pass


SECURITY = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=(), display-capture=()",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class LocalOnly:
    def __init__(self, app, host, prefix):
        self.app, self.host, self.prefix = app, host, prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        req = Request(scope)
        headers = req.headers
        origin = headers.get("origin")
        if (
            headers.get("host") != self.host
            or not scope["path"].startswith(self.prefix)
            or (origin and origin != "http://" + self.host)
            or headers.get("sec-fetch-site") == "cross-site"
        ):
            return await Response(status_code=403)(scope, receive, send)

        async def secure(event):
            if event["type"] == "http.response.start":
                event["headers"] = list(event["headers"]) + [
                    (k.lower().encode(), v.encode()) for k, v in SECURITY.items()
                ]
            await send(event)

        await self.app(scope, receive, secure)


def fail(message, code=400):
    return JSONResponse({"error": message}, status_code=code)


async def body(request):
    size = request.headers.get("content-length")
    if size and (not size.isdigit() or int(size) > MAX_BYTES):
        raise UserError("文件过大，请选择 512 MB 以内的视频。")
    buf = io.BytesIO()
    async for chunk in request.stream():
        if buf.tell() + len(chunk) > MAX_BYTES:
            raise UserError("文件过大，请选择 512 MB 以内的视频。")
        buf.write(chunk)
    if not buf.tell():
        raise UserError("视频文件为空，请重新选择。")
    buf.seek(0)
    return buf


class Workspace:
    def __init__(self, keys=None):
        self.active = None
        self.link_progress = None
        self.last_seen = time.monotonic()
        self.leaving = False
        self.keys = keys or KeyStore()
        self.budget = Budget(self.keys.path.with_name("allowance.sqlite3"))

    def touch(self, leaving=False):
        self.last_seen = time.monotonic()
        self.leaving = leaving

    async def status(self, request):
        self.touch()
        return JSONResponse(
            {
                "demos": [k for k in ("zh", "en") if (DEMOS / (k + ".mp4")).is_file()],
                **self.settings_state(),
            }
        )

    def settings_state(self):
        try:
            spending = self.budget.status()
        except BudgetError:
            spending = None
        return {
            "deepseek": self.keys.status(),
            "budget": spending,
            "local": has_local_model(),
        }

    async def settings(self, request):
        """Only the page served by this local session may update credentials."""
        self.touch()
        if self.active:
            return fail("请等待本次识别结束。", 409)
        if (
            request.headers.get("x-liptrace-settings") != "1"
            or request.headers.get("content-type", "").partition(";")[0] != "application/json"
        ):
            return fail("设置请求无效。", 403)
        length = request.headers.get("content-length", "")
        if not length.isdigit() or len(length) > 4 or not 1 <= int(length) <= 2048:
            return fail("设置请求过长或为空。", 413)
        try:
            values = json.loads(await asyncio.wait_for(request.body(), timeout=5))
        except (ValueError, RecursionError, TimeoutError, ClientDisconnect):
            return fail("无法读取设置。")
        if not isinstance(values, dict):
            return fail("设置请求无效。")
        action = values.get("action")
        try:
            if action == "use" and isinstance(values.get("remember"), bool):
                self.keys.set(values.get("key"), values["remember"])
            elif action == "forget":
                self.keys.clear()
            elif action == "verify":
                key = validate_key(values["key"]) if values.get("key") else self.keys.current()
                await asyncio.to_thread(deepseek.check_connection, key)
            elif action == "budget":
                self.budget.set_limit(values.get("cents"))
            else:
                return fail("未知的设置操作。")
        except UserError as exc:
            return fail(str(exc))
        except Unavailable as exc:
            return fail(deepseek.message(str(exc)))
        except BudgetError as exc:
            return fail(
                "请输入有效的累计预算金额。" if str(exc) == "limit" else deepseek.message("ledger")
            )
        return JSONResponse(self.settings_state())

    async def stop(self, request):
        current = self.active
        if current is not None and request.query_params.get("id") == current[0]:
            current[1].set()
            # The native encoder can only stop at the next Python checkpoint.
            # Acknowledge after it lets go of the single shared tracker.
            until = time.monotonic() + 12
            while self.active is current and time.monotonic() < until:
                await asyncio.sleep(0.04)
        return Response(status_code=204)

    async def leave(self, request):
        self.touch(leaving=True)
        if self.active is not None:
            self.active[1].set()
        return Response(status_code=204)

    async def link(self, request):
        """Only an explicit local POST may contact a video source. No URL in access logs."""
        self.touch()
        job_id = request.query_params.get("id", "")
        if request.headers.get("x-liptrace-link") != "1":
            return fail("链接请求无效。", 403)
        if not job_id.isalnum() or len(job_id) > 64:
            return fail("请求标识无效。")
        if request.method == "GET":
            if self.active and self.active[0] == job_id and self.link_progress:
                return JSONResponse(self.link_progress)
            return Response(status_code=204)
        if request.method != "POST":
            return Response(status_code=405)
        if self.active:
            return fail("上一次处理还未结束，请稍后再试。", 409)
        if request.headers.get("content-type", "").partition(";")[0] != "application/json":
            return fail("链接请求无效。", 403)
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or len(size) > 5 or not 1 <= int(size) <= 16384:
            return fail("链接过长或为空。", 413)
        cancelled = threading.Event()
        self.active = (job_id, cancelled)

        def check():
            if cancelled.is_set():
                raise Cancelled

        def progress(message, loaded, total):
            check()
            self.link_progress = {"message": message, "loaded": loaded, "total": total}

        try:
            try:
                values = json.loads(await asyncio.wait_for(request.body(), timeout=5))
            except (ValueError, RecursionError, TimeoutError, ClientDisconnect):
                return fail("无法读取链接。")
            if not isinstance(values, dict) or not isinstance(values.get("url"), str):
                return fail(links.INPUT_ERROR)
            check()
            task = asyncio.create_task(
                asyncio.to_thread(
                    links.load,
                    values["url"],
                    values.get("start"),
                    values.get("end"),
                    check=check,
                    progress=progress,
                )
            )
            while not task.done():
                await asyncio.wait([task], timeout=0.35)
                if await request.is_disconnected():
                    cancelled.set()
            clip = task.result()
            check()
        except Cancelled:
            return fail("已取消载入。", 409)
        except UserError as exc:
            return fail(str(exc))
        except Exception:
            # A network exception can contain private query parameters or signed CDN URLs.
            return fail("视频载入失败，请检查链接，或直接导入本机文件。", 422)
        finally:
            cancelled.set()
            self.active = self.link_progress = None
            self.last_seen = time.monotonic()

        async def content():
            view = memoryview(clip.data)
            for start in range(0, len(view), 256 * 1024):
                yield view[start : start + 256 * 1024]

        return StreamingResponse(
            content(),
            media_type=clip.mime,
            headers={
                "Content-Length": str(len(clip.data)),
                "X-LipTrace-Clip": json.dumps(clip.info(), ensure_ascii=True, allow_nan=False),
            },
        )

    async def action(self, request):
        self.touch()
        if self.active:
            return fail("上一次处理还未结束，请稍后再试。", 409)
        params = request.query_params
        job_id = params.get("id", "")
        if not job_id.isalnum() or len(job_id) > 64:
            return fail("请求标识无效。")
        is_preview = request.url.path.endswith("/preview")
        lang = params.get("lang", "zh")
        correct = params.get("correct", "1")
        if correct not in ("0", "1"):
            return fail("大模型纠错选项无效。")
        # The 1.1 client didn't name a model. Never send older clients' text online.
        provider = params.get("provider", "local")
        if provider not in ("deepseek", "local"):
            return fail("校对模型无效。")
        style = params.get("style", "meaning")
        if style not in meaning.STYLES:
            return fail("还原方式无效。")
        client = None
        if provider == "deepseek" and correct == "1" and not is_preview:
            client = deepseek.DeepSeek(self.keys, self.budget)
        try:
            choices = from_header(request.headers.get("x-liptrace-choices"))
            topic = ""
            if client is not None and style == "meaning":
                topic = meaning.topic_header(request.headers.get("x-liptrace-topic"))
            segment = Segment(
                float(params.get("start", "0")),
                float(params["end"]) if params.get("end") else None,
                tuple(map(float, params["focus"].split(","))) if params.get("focus") else None,
            )
        except UserError as exc:
            return fail(str(exc))
        except ValueError:
            return fail("时间范围或取景坐标无效。")

        cancelled = threading.Event()
        self.active = (job_id, cancelled)
        try:
            buf = await asyncio.wait_for(body(request), timeout=120)
        except (UserError, ClientDisconnect, TimeoutError) as exc:
            self.active = None
            return fail(str(exc) if isinstance(exc, UserError) else "视频读取中断，请重试。")
        except BaseException:
            self.active = None
            raise

        def check():
            if cancelled.is_set():
                raise Cancelled

        if is_preview:
            try:
                video = await asyncio.to_thread(preview, buf, check)
                return Response(video, media_type="video/mp4")
            except Cancelled:
                return fail("已取消。", 409)
            except UserError as exc:
                return fail(str(exc))
            except Exception:
                logging.exception("Preview conversion failed")
                return fail("无法生成预览。请使用 H.264 编码的 MP4 文件。", 422)
            finally:
                buf.close()
                self.active = None

        loop = asyncio.get_running_loop()
        queue = asyncio.Queue()

        def send(payload):
            loop.call_soon_threadsafe(queue.put_nowait, payload)

        def progress(message, fraction):
            check()
            send({"type": "progress", "message": message, "progress": round(fraction, 3)})

        def run():
            try:
                progress("正在准备本地识别", 0.005)
                from .pipeline import analyse

                result = analyse(
                    buf,
                    lang,
                    segment,
                    progress,
                    check,
                    choices=choices,
                    correct=correct == "1",
                    provider=provider,
                    client=client,
                    style=style,
                    topic=topic,
                )
                send({"type": "result", "result": result})
            except Cancelled:
                send({"type": "cancelled"})
            except UserError as exc:
                send({"type": "error", "error": str(exc)})
            except Exception:
                logging.exception("Analysis failed")
                send(
                    {
                        "type": "error",
                        "error": "本地识别失败。请尝试另一段视频，或运行“安装或修复.cmd”。",
                    }
                )
            finally:
                buf.close()

        def finished(_):
            self.active = None
            self.last_seen = time.monotonic()

        # Even a disconnect just before the first response byte must free the slot.
        task = asyncio.create_task(asyncio.to_thread(run))
        task.add_done_callback(finished)

        async def stream():
            try:
                while True:
                    try:
                        msg = await asyncio.wait_for(queue.get(), timeout=1.2)
                    except TimeoutError:
                        if await request.is_disconnected():
                            break
                        yield b"\n"
                        continue
                    if msg["type"] != "progress":
                        await asyncio.shield(task)
                    yield (json.dumps(msg, ensure_ascii=False, allow_nan=False) + "\n").encode()
                    if msg["type"] != "progress":
                        break
            finally:
                cancelled.set()
                with suppress(asyncio.CancelledError):
                    await asyncio.shield(task)

        return StreamingResponse(stream(), media_type="application/x-ndjson")


def create_app(host, token, workspace=None):
    state = workspace or Workspace()
    prefix = "/" + token + "/"

    async def page(req):
        state.touch()
        return FileResponse(ROOT / "web/index.html", media_type="text/html")

    async def resource(req):
        name = req.path_params["file"]
        if name in ("app.js", "style.css", "icon.svg"):
            return FileResponse(ROOT / "web" / name)
        if name in ("zh.mp4", "en.mp4") and (DEMOS / name).is_file():
            return FileResponse(DEMOS / name, media_type="video/mp4")
        return Response(status_code=404)

    app = Starlette(
        routes=[
            Route(prefix, page),
            Route(prefix + "status", state.status),
            Route(prefix + "settings", state.settings, methods=["POST"]),
            Route(prefix + "link", state.link, methods=["GET", "POST"]),
            Route(prefix + "analyse", state.action, methods=["POST"]),
            Route(prefix + "preview", state.action, methods=["POST"]),
            Route(prefix + "cancel", state.stop, methods=["POST"]),
            Route(prefix + "leave", state.leave, methods=["POST"]),
            Route(prefix + "{file}", resource),
        ]
    )
    app.add_middleware(LocalOnly, host=host, prefix=prefix)
    return app
