"""One private Qwen worker per video. No HTTP service, API keys or transcript cache."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from queue import Empty, SimpleQueue

from .assets import UserError, asset, verify_engine

MODEL = "Qwen3-4B-Instruct-2507"
WEIGHTS = MODEL + "-Q5_K_M.gguf"


class Unavailable(Exception):
    """The optional text pass failed. Never let it erase a visual result."""


def _read(pipe, inbox):
    try:
        while line := pipe.readline(65536):
            inbox.put(line)
    except (OSError, ValueError):
        pass
    finally:
        inbox.put(None)


class LocalModel:
    """Send exactly one short request at a time, polling for cancellation."""

    def __init__(self, check, cpu=False):
        self.check = check
        self.cpu = cpu
        self.process = None
        self.backend = None

    def __enter__(self):
        self.check()
        try:
            self.root = verify_engine()
            self.weights = asset(WEIGHTS)
        except (OSError, KeyError, UserError) as exc:
            raise Unavailable("assets") from exc
        self.check()
        self._start()
        return self

    def _start(self):
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            exe = exe.with_name("python.exe")
        # Keep prompts out of process listings. Ignore environment overrides
        # that could load an unrelated plugin or change device selection.
        env = {
            key: val
            for key, val in os.environ.items()
            if not key.upper().startswith(("LLAMA_", "GGML_", "VK_", "DEEPSEEK_"))
        }
        args = [
            str(exe),
            "-I",
            "-S",
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).with_name("_llama.py")),
            str(self.root),
            str(self.weights),
            "cpu" if self.cpu else "auto",
        ]
        try:
            self.process = subprocess.Popen(
                args,
                cwd=self.root,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.inbox = SimpleQueue()
            threading.Thread(target=_read, args=(self.process.stdout, self.inbox), daemon=True).start()
            self.backend = self._receive(60).get("backend")
            if self.backend not in ("cpu", "vulkan"):
                raise Unavailable("runtime")
        except (OSError, Unavailable) as exc:
            self.close()
            if isinstance(exc, Unavailable) and exc.args == ("timeout",):
                raise
            if self.cpu or isinstance(exc, OSError):
                raise Unavailable("startup") from exc
            self.cpu = True
            self._start()
        except BaseException:
            self.close()
            raise

    def _receive(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check()
            try:
                line = self.inbox.get(timeout=0.06)
            except Empty:
                continue
            try:
                if line and line.endswith(b"\n"):
                    msg = json.loads(line)
                    if isinstance(msg, dict):
                        return msg
            except (ValueError, RecursionError):
                pass
            raise Unavailable("runtime")
        raise Unavailable("timeout")

    def complete(self, prompt, max_tokens=160):
        answer = self._request(prompt, max_tokens, False)
        return answer if isinstance(answer, str) else None

    def preference(self, prompt):
        """Next-token logit gap for labels A and B. Not a confidence score."""
        gap = self._request(prompt, 1, True)
        return gap if isinstance(gap, float) and math.isfinite(gap) else 0.0

    def _request(self, prompt, max_tokens, compare):
        self.check()
        data = json.dumps(
            {"prompt": prompt, "max_tokens": max_tokens, "compare": compare}, ensure_ascii=False
        )
        try:
            self.process.stdin.write(data.encode("utf8") + b"\n")
            self.process.stdin.flush()
            reply = self._receive(45)
            if "answer" not in reply:
                raise Unavailable("runtime")
            return reply["answer"]
        except (OSError, Unavailable) as exc:
            if isinstance(exc, Unavailable) and exc.args == ("timeout",):
                raise
            if self.cpu or self.backend != "vulkan":
                raise Unavailable("runtime") from exc
            self.close()
            self.check()
            self.cpu = True
            self._start()
            return self._request(prompt, max_tokens, compare)

    def close(self, graceful=False):
        process, self.process = self.process, None
        if process is None:
            return
        with suppress(OSError):
            process.stdin.close()
        if graceful:
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=1.5)
        if process.poll() is None:
            with suppress(OSError):
                process.kill()
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=3)
        with suppress(OSError):
            process.stdout.close()

    def __exit__(self, exc_type, *_):
        self.close(graceful=exc_type is None)
