"""Per-session DeepSeek key, with opt-in DPAPI persistence for the Windows user."""

from __future__ import annotations

import ctypes as c
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .assets import UserError


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def _dpapi(data: bytes, *, encrypt: bool) -> bytes:
    """Windows DPAPI user scope. No machine-wide flag and no interactive prompt."""
    if os.name != "nt":
        raise OSError("DPAPI unavailable")
    dll = c.WinDLL("crypt32", use_last_error=True)
    fn = dll.CryptProtectData if encrypt else dll.CryptUnprotectData
    pointer = c.c_void_p
    fn.restype = c.c_int
    fn.argtypes = [c.POINTER(Blob), pointer, pointer, pointer, pointer, c.c_uint32, c.POINTER(Blob)]
    free = c.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [pointer], pointer
    buffer = c.create_string_buffer(data)
    source = Blob(len(data), c.addressof(buffer))
    out = Blob()
    try:
        if not fn(c.byref(source), None, None, None, None, 1, c.byref(out)):
            raise OSError("DPAPI failed")
        return c.string_at(out.data, out.size)
    finally:
        c.memset(c.addressof(buffer), 0, len(buffer))
        if out.data:
            c.memset(out.data, 0, out.size)
            free(out.data)


def validate_key(key):
    # Do not include rejected text in exceptions, logs or status responses.
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_.~-]{16,256}", key.strip()):
        raise UserError("请粘贴完整的 DeepSeek API 密钥，不要附带引号或 Bearer 前缀。")
    return key.strip()


class KeyStore:
    """Never return a credential, including its suffix, to the browser."""

    def __init__(self, path=None):
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        self.path = path or base / "LipTrace" / "deepseek.dpapi"
        self.session = None
        self.saved = None
        self.environment = None
        self.read_error = False
        env = os.environ.get("DEEPSEEK_API_KEY")
        if env:
            try:
                self.environment = validate_key(env)
            except UserError:
                self.read_error = True
        try:
            if self.path.exists():
                if not 0 < self.path.stat().st_size <= 8192:
                    raise OSError("Unexpected credential size")
                self.saved = validate_key(_dpapi(self.path.read_bytes(), encrypt=False).decode("ascii"))
        except (OSError, UnicodeError, UserError):
            self.read_error = True

    def current(self):
        return self.session or self.saved or self.environment

    def status(self):
        source = (
            "session" if self.session else "saved" if self.saved else "env" if self.environment else None
        )
        return {
            "source": source,
            "saved": self.path.is_file(),
            "read_error": self.read_error and not source,
        }

    def set(self, value, remember=False):
        key = validate_key(value)
        if not remember:
            self.session = key
            return
        tmp = None
        try:
            encrypted = _dpapi(key.encode("ascii"), encrypt=True)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
                tmp = Path(file.name)
                file.write(encrypted)
            tmp.replace(self.path)
        except OSError:
            raise UserError("Windows 无法保存密钥。可取消勾选记住密钥，仅在本次使用。") from None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        self.saved, self.session, self.read_error = key, None, False

    def clear(self):
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            raise UserError("无法移除本机已保存的密钥。请检查文件权限。") from None
        self.saved = self.session = None
        self.read_error = False
