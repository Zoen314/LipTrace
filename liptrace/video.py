"""Read a local video track from a seekable binary stream. Never decode audio."""

from __future__ import annotations

import io
import math
from contextlib import contextmanager
from dataclasses import dataclass

import av
import numpy as np

from .assets import UserError

FPS = 25
MAX_SECONDS = 300
MAX_BYTES = 512 * 1024 * 1024
MAX_PIXELS = 4096 * 2304


@dataclass
class Segment:
    start: float = 0.0
    end: float | None = None
    focus: tuple[float, float, float, float] | None = None

    def __post_init__(self):
        if not math.isfinite(self.start) or not 0 <= self.start <= 86400:
            raise UserError("开始时间无效。")
        if self.end is not None:
            if not math.isfinite(self.end) or self.end - self.start < 0.48:
                raise UserError("选取的片段太短，建议截取一句完整的话。")
            if self.end - self.start > MAX_SECONDS + 0.001:
                raise UserError("一次最多分析 5 分钟。请先调整起止时间。")
        if self.focus is not None:
            if len(self.focus) != 4 or not all(math.isfinite(v) and 0 <= v <= 1 for v in self.focus):
                raise UserError("取景范围无效，请重新框选。")
            x, y, r, b = self.focus
            if r - x < 0.04 or b - y < 0.04:
                raise UserError("框选范围太小，请圈住整张脸并留一点边距。")


def container_type(head):
    # Strict allowlist. A playlist, path, URL or manifest must never cause
    # FFmpeg to open a nested resource or connect to an external service.
    if head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
        return "mov"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "matroska"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "avi"
    raise UserError("文件格式无法识别。请选择 MP4、MOV、WebM、MKV 或 AVI 视频。")


def validate_size(width, height):
    if min(width, height) < 48:
        raise UserError("画面太小，无法定位嘴部，请换一段清晰视频。")
    if width * height > MAX_PIXELS or max(width, height) > 4096:
        raise UserError("视频分辨率过大。请转成 1080p 或 4K 后重试。")


@contextmanager
def opened(source):
    source.seek(0)
    fmt = container_type(source.read(32))
    source.seek(0)
    try:
        with av.open(
            source,
            mode="r",
            format=fmt,
            container_options={
                "protocol_whitelist": "pipe",
                "max_streams": "32",
            },
        ) as container:
            if not container.streams.video:
                raise UserError("文件中没有视频画面。请选择带有正面人脸的视频。")
            track = container.streams.video[0]
            validate_size(track.width, track.height)
            track.thread_count = 3
            yield container, track
    except (av.FFmpegError, OverflowError, ValueError, OSError) as exc:
        raise UserError("视频解码失败。请确认视频完整，或转为 H.264 编码的 MP4 后重试。") from exc


def oriented(frame, focus=None, largest=1280):
    w, h = frame.width, frame.height
    validate_size(w, h)
    # Do not shrink a small selected face until after cropping.
    scale = min(1.0, largest / max(w, h)) if focus is None else 1.0
    bgr = frame.reformat(width=round(w * scale), height=round(h * scale), format="bgr24").to_ndarray()
    turns = round(frame.rotation / 90) % 4
    if turns:
        bgr = np.rot90(bgr, turns)
    if focus:
        h, w = bgr.shape[:2]
        x, y, r, b = focus
        bgr = bgr[round(y * h) : round(b * h), round(x * w) : round(r * w)]
        if min(bgr.shape[:2]) < 42:
            raise UserError("框选范围太小，请扩大到整张脸。")
    return np.ascontiguousarray(bgr)


def sampled(container, track, segment, check):
    """Nearest neighbour at 25 Hz, driven by PTS (also works with VFR)."""
    rate = float(track.average_rate or track.guessed_rate or FPS)
    if rate <= 0 or rate > 500:
        rate = FPS
    start, end = segment.start, segment.end
    origin = float((track.start_time or 0) * track.time_base)
    if start >= 3 and track.duration is not None:
        try:
            container.seek(int((origin + start) / track.time_base), stream=track, backward=True)
        except av.FFmpegError:
            # e.g. a camera WebM without a cue table.
            pass
    offset, previous, prev_at, seen = 0, None, None, 0
    period = 1 / rate
    for i, frame in enumerate(container.decode(track)):
        check()
        if i > 250_000:
            raise UserError("视频帧数过多，建议先截取需要的片段。")
        at = float(frame.time) - origin if frame.time is not None else i / rate
        if not math.isfinite(at):
            raise UserError("视频时间信息有误，请转换为固定帧率再试。")
        if prev_at is not None and at <= prev_at:
            continue
        if prev_at is not None:
            gap = at - prev_at
            if gap < 0.3:
                period = gap
            midpoint = (prev_at + at) * 0.5
            while start + offset / FPS < midpoint - 1e-7:
                when = start + offset / FPS
                if end is not None and when >= end - 1e-7:
                    return
                if offset >= MAX_SECONDS * FPS:
                    raise UserError("视频超过 5 分钟，请缩小识别范围。")
                # Gaps must not turn one frame into seconds of 'speech'.
                yield previous if abs(when - prev_at) < 0.25 else None
                offset += 1
        previous, prev_at = frame, at
        seen += 1
        if end is not None and at > end + 0.5:
            break
    if not seen:
        raise UserError("这个时间段没有可读取的画面，请检查视频和起止时间。")
    stop_at = prev_at + min(period, 0.25)
    if end is not None:
        stop_at = min(stop_at, end)
    while start + offset / FPS < stop_at - 1e-7:
        if offset >= MAX_SECONDS * FPS:
            raise UserError("视频超过 5 分钟，请缩小识别范围。")
        yield previous if abs(start + offset / FPS - prev_at) < 0.25 else None
        offset += 1


def duration(track, container):
    if track.duration is not None:
        return float(track.duration * track.time_base)
    if container.duration is not None:
        return container.duration / av.time_base
    return None


def preview(source, check):
    """Silent 720p fallback for browser-unsupported codecs, in memory only."""
    buf = io.BytesIO()
    with opened(source) as (container, track):
        seconds = duration(track, container)
        if seconds and seconds > MAX_SECONDS + 1:
            raise UserError("这种格式需要先转码，超过 5 分钟请先截短或转成 H.264 MP4。")
        with av.open(buf, mode="w", format="mp4") as dest:
            stream = None
            written = 0
            for i, frame in enumerate(sampled(container, track, Segment(), check)):
                if frame is None:
                    continue
                image = oriented(frame, largest=1280)
                h, w = image.shape[:2]
                if stream is None:
                    stream = dest.add_stream(
                        "libx264", rate=FPS, options={"crf": "18", "preset": "veryfast"}
                    )
                    stream.width, stream.height, stream.pix_fmt = w // 2 * 2, h // 2 * 2, "yuv420p"
                    stream.thread_count = 3
                if (stream.width, stream.height) != (w // 2 * 2, h // 2 * 2):
                    raise UserError("视频中途改变尺寸，建议先转成固定分辨率。")
                output = av.VideoFrame.from_ndarray(
                    image[: stream.height, : stream.width], format="bgr24"
                )
                output.pts = i
                dest.mux(stream.encode(output))
                written += 1
                if buf.tell() > MAX_BYTES:
                    raise UserError("预览文件过大，建议先截短视频。")
            if not written:
                raise UserError("没有可播放的视频帧。")
            dest.mux(stream.encode())
    return buf.getvalue()
