"""Orchestrate sampling, motion segmentation, decoding and review cues."""

from __future__ import annotations

import time
from difflib import SequenceMatcher
from itertools import pairwise

import numpy as np

from .assets import UserError
from .choices import prepare_choices
from .correction import proofread
from .video import FPS, Segment, duration, opened, oriented, sampled
from .vision import motion, motion_series, tracker


def _noop(*args):
    pass


def contiguous(observations):
    """Split on lost tracks and abrupt changes of scale or location."""
    first = last = -1
    for i, face in enumerate(observations):
        if face is None:
            continue
        if last >= 0:
            prior = observations[last]
            jump = np.hypot(face.x - prior.x, face.y - prior.y)
            if (
                i - last > 5
                or jump > max(0.13, 1.4 * prior.scale)
                or not 0.52 < face.scale / prior.scale < 1.92
            ):
                yield first, last + 1
                first = -1
        if first == -1:
            first = i
        last = i
    if first != -1:
        yield first, last + 1


def active_ranges(seq, start, stop):
    """Exclude sustained near-static runs while retaining short closures and context."""
    valid = [i for i in range(start, stop) if seq[i] is not None]
    if len(valid) < 12:
        return
    window = 16
    if len(valid) < window:
        yield start, stop
        return
    aperture, delta = motion_series([seq[i] for i in valid])
    # A short mouth closure alone must not suppress a bilabial consonant.
    # Require little change in both aperture and local image texture.
    views = np.lib.stride_tricks.sliding_window_view
    small = np.ptp(views(aperture, window), axis=1) < 0.03
    quiet = np.percentile(views(delta, window - 2), 80, axis=1) < 2.6
    covered = np.convolve((small & quiet).astype(int), np.ones(window, int)) > 0
    cuts = np.flatnonzero(np.diff(np.r_[False, covered, False]))
    current = start
    for left, right in cuts.reshape(-1, 2):
        # Allow 200 ms on each side for the decoder to see onset and release.
        boundary = valid[left]
        if boundary - current >= 8:
            yield current, min(stop, boundary + 5)
        current = max(current, valid[right - 1] + 1 - 5)
    if stop - current >= 12:
        yield current, stop


def split_windows(seq, start, stop, max_frames):
    """Find quieter places to cut long runs, retaining complete short clips."""
    if stop - start < 12:
        return
    opening = np.array([v.opening if v else np.nan for v in seq[start:stop]])
    known = np.flatnonzero(np.isfinite(opening))
    opening = np.interp(np.arange(stop - start), known, opening[known])
    velocity = np.abs(np.gradient(opening))
    energy = np.convolve(velocity + 0.17 * opening, np.ones(9) / 9, mode="same")
    offset = start
    while stop - offset > max_frames:
        lo = offset + round(0.57 * max_frames)
        hi = min(offset + max_frames, stop - 32)
        indices = np.arange(lo, hi + 1)
        scores = energy[indices - start] + 0.012 * np.abs((indices - offset) / max_frames - 0.8)
        cut = int(indices[np.argmin(scores)])
        yield offset, cut
        offset = cut
    if stop - offset >= 12:
        yield offset, stop


def fill_short_gaps(seq):
    valid = [k for k, v in enumerate(seq) if v is not None]
    out = np.empty((len(seq), 88, 88), dtype=np.uint8)
    for k in valid:
        out[k] = seq[k].patch
    out[: valid[0]] = out[valid[0]]
    out[valid[-1] + 1 :] = out[valid[-1]]
    for i, j in pairwise(valid):
        for k in range(i + 1, j):
            f = (k - i) / (j - i)
            out[k] = np.rint((1 - f) * out[i] + f * out[j])
    return out


def segment_quality(good):
    opening, residual = motion(good)
    if opening < 0.032 or residual < 2.5:
        return None
    flags = []
    width = np.median([s.width for s in good])
    if width < 32:
        flags.append("嘴部偏小")
    if np.mean([s.yaw > 0.23 for s in good]) > 0.25:
        flags.append("侧脸较多")
    if np.mean([s.multiple for s in good]) > 0.10:
        flags.append("多人入镜")
    if np.median([s.sharpness for s in good]) < 35:
        flags.append("画面偏糊")
    if opening < 0.070:
        flags.append("唇动较弱")
    return flags


def analyse(
    source,
    lang="zh",
    segment=None,
    progress=_noop,
    check=_noop,
    *,
    choices=None,
    correct=True,
    provider="local",
    client=None,
    style="meaning",
    topic="",
):
    """Produce reviewable, approximate segment timestamps in original file time."""
    started = time.perf_counter()
    if lang not in ("zh", "news", "en"):
        raise UserError("请选择普通话、新闻播报或英语。")
    if choices is not None:
        if lang != "zh":
            raise UserError("短句比对仅适用于普通话模式。")
        choices = prepare_choices(choices)
    segment = segment or Segment()
    progress("正在打开视频", 0.01)
    check()
    obs = []
    with opened(source) as (container, track):
        seconds = duration(track, container)
        rate = float(track.average_rate or track.guessed_rate or FPS)
        end = segment.end if segment.end is not None else seconds
        if end is not None and end - segment.start > 300.01:
            raise UserError("一次最多分析 5 分钟，请缩小识别范围。")
        expected = int((end - segment.start) * FPS) if end else 0
        detector = tracker()
        previous = None
        result = None
        for idx, frame in enumerate(sampled(container, track, segment, check)):
            if frame is None:
                result = None
            elif frame is not previous:
                result = detector.observe(oriented(frame, segment.focus))
            previous = frame
            obs.append(result)
            if idx % 6 == 0:
                part = min(1.0, idx / expected) if expected > 0 else idx / (idx + 125)
                progress("正在跟踪唇部", 0.03 + part * 0.54)

    check()
    count = len(obs)
    if count < 12:
        raise UserError("有效画面不足半秒，请选取一句完整的话再试。")
    found = sum(v is not None for v in obs)
    if found < 12:
        raise UserError("未定位到清晰的人脸和嘴部。请选正面、光线均匀且嘴部无遮挡的视频。")
    if sum(v is not None and v.multiple for v in obs) > found * 0.16:
        raise UserError("检测到多张人脸。请用“框选人物”圈住一张完整的脸，再开始识别。")
    # A trace is only a relative record of mouth opening, never a confidence score.
    trace = [None if o is None else round(o.opening, 3) for o in obs]
    warnings = []
    if rate < 18:
        warnings.append("原视频帧率偏低，快速口型可能丢失。")
    if found / count < 0.90:
        warnings.append("有些画面未能定位嘴部，已跳过较长的缺口。")
    windows = []
    runs = [
        (track, a, b)
        for track, (left, right) in enumerate(contiguous(obs))
        for a, b in active_ranges(obs, left, right)
    ]
    if found - sum(b - a for _, a, b in runs) >= FPS:
        warnings.append("已跳过持续静止或唇动很弱的画面。")
    for track, a, b in runs:
        for i, j in split_windows(obs, a, b, 190 if lang == "news" else 265):
            good = [v for v in obs[i:j] if v is not None]
            if len(good) < 12 or len(good) < 0.70 * (j - i):
                continue
            flags = segment_quality(good)
            if flags is not None:
                windows.append((track, i, j, flags))
    if not windows:
        raise UserError("未发现持续、清晰的唇动。请正对镜头说一句完整的话，避免照片、遮挡或频繁切镜。")
    if choices and (len(windows) != 1 or count > 10 * FPS):
        warnings.append("本次只做了自由识别。短句比对需要截取 10 秒内的一句连续发言。")
        choices = None

    progress("正在载入本地模型", 0.58)
    if lang == "news":
        from .news import news_model

        net = news_model()
    else:
        from .network import model

        net = model(lang)
    rows = []
    evidence = []
    stop = segment.start + count / FPS
    if segment.end is not None:
        stop = min(stop, segment.end)
    elif seconds is not None and segment.start < seconds:
        stop = min(stop, seconds)
    previous_track = None
    for k, (track, i, j, flags) in enumerate(windows):
        check()
        share = 0.22 if correct else 0.36
        progress(f"正在识别第 {k + 1} 段，共 {len(windows)} 段", 0.63 + share * k / len(windows))
        extra = {"choices": choices} if choices else {}
        reading = net.predict(fill_short_gaps(obs[i:j]), check=check, evidence=correct, **extra)
        if not reading.text:
            continue
        if not reading.ctc_text or "□" in reading.text:
            flags.append("建议复核")
        elif SequenceMatcher(None, reading.ctc_text, reading.text, autojunk=False).ratio() < 0.55:
            flags.append("解码分歧较大")
        begin_time = segment.start + i / FPS
        end_time = min(stop, segment.start + j / FPS)
        if end_time <= begin_time:
            continue
        evidence.append(reading.evidence)
        rows.append(
            {
                "start": round(begin_time, 3),
                "end": round(end_time, 3),
                "text": reading.text,
                "alternatives": reading.alternatives,
                "cues": [
                    {
                        "word": word,
                        "at": round(begin_time + ratio * (end_time - begin_time), 3),
                        "different": different,
                    }
                    for word, ratio, different in reading.cues
                ],
                "flags": flags,
                "comparison": reading.comparison,
            }
        )
        if previous_track is not None and track != previous_track:
            rows[-1]["context_break"] = True
        previous_track = track
    check()
    if not rows:
        raise UserError("检测到了唇动，但模型无法形成可用文本。请检查所选语言，或换一段更清晰的近景。")
    if len(rows) < len(windows):
        warnings.append("部分片段没有识别出文字，导出前请回看原视频。")
    correction = proofread(
        rows,
        lang,
        correct,
        progress,
        check,
        warnings,
        evidence,
        provider=provider,
        client=client,
        style=style,
        topic=topic,
    )
    progress("识别完成", 1.0)
    return {
        "lang": lang,
        "correction": correction,
        "segments": rows,
        "trace": trace,
        "start": segment.start,
        "end": round(stop, 3),
        "fps": FPS,
        "coverage": round(found / count, 4),
        "seconds": round(time.perf_counter() - started, 2),
        "warnings": warnings,
    }
