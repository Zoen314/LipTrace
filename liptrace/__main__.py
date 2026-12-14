"""Optional file/console entry point. No UI or network listener is started."""

from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

from .assets import UserError
from .video import MAX_BYTES, Segment


def srt_stamp(t):
    seconds, ms = divmod(round(t * 1000), 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def render(data, kind):
    if kind == "json":
        return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    values = []
    for segment in data["segments"]:
        text = segment["text"].strip()
        if not text:
            continue
        if kind == "srt":
            stamp = srt_stamp(segment["start"]) + " --> " + srt_stamp(segment["end"])
            values.append(f"{len(values) + 1}\n{stamp}\n{text}")
        else:
            values.append(text)
    return ("\n\n" if kind == "srt" else "\n").join(values) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m liptrace", description="唇迹 · 从本机视频或公开视频链接推测字幕，仅使用画面。"
    )
    parser.add_argument("video", help="本机视频路径或完整视频网址")
    parser.add_argument("--url", action="store_true", help="将输入作为分享文案、BV 号或视频链接解析")
    parser.add_argument(
        "--lang", choices=("zh", "news", "en"), default="zh", help="普通话 zh、中文播报 news 或英语 en"
    )
    parser.add_argument("--start", type=float, help="开始秒数，默认采用链接中的播放时间或 0")
    parser.add_argument("--end", type=float, help="结束秒数")
    parser.add_argument(
        "--provider",
        choices=("deepseek", "local"),
        default="local",
        help="指定 deepseek 将字幕、候选和可选场景提示发送到 DeepSeek Flash，按量计费。默认本地处理。",
    )
    parser.add_argument(
        "--style",
        choices=("meaning", "literal"),
        default="meaning",
        help="DeepSeek 默认根据语境还原大意，literal 选择保守校对。",
    )
    parser.add_argument(
        "--topic", default="", help="可选的场景提示，会随字幕发送给 DeepSeek，最多 160 字"
    )
    parser.add_argument("--no-correct", action="store_true", help="关闭校对，直接输出唇语识别原文")
    parser.add_argument(
        "--focus",
        nargs=4,
        type=float,
        metavar=("L", "T", "R", "B"),
        help="旋转校正后画面的左、上、右、下边界，数值在 0 到 1 之间",
    )
    parser.add_argument(
        "--format", choices=("txt", "srt", "json"), help="默认按目标文件扩展名判断，无文件时输出纯文本"
    )
    parser.add_argument(
        "-o", "--output", type=Path, help="保存到新文件。默认输出到终端，已有文件不会被覆盖"
    )
    parser.add_argument(
        "--choices", type=Path, help="可选的普通话比对短句，每行一句的 UTF-8 文件，配合 JSON 查看"
    )
    args = parser.parse_args(argv)
    try:
        if args.topic and (args.provider != "deepseek" or args.style != "meaning" or args.no_correct):
            raise UserError("场景提示只适用于 DeepSeek 语义还原。")
        online = args.url or args.video.lower().startswith(("https://", "http://"))
        focus = tuple(args.focus) if args.focus else None
        if not online:
            path = Path(args.video)
            segment = Segment(args.start or 0, args.end, focus)
            if not path.is_file():
                raise UserError("找不到指定视频。")
            if path.stat().st_size > MAX_BYTES:
                raise UserError("视频文件超过 512 MB。")
        if args.output and args.output.exists():
            raise UserError("输出文件已存在，请换一个文件名。")
        kind = args.format or (args.output.suffix[1:].lower() if args.output else "txt")
        if kind not in ("srt", "json", "txt"):
            raise UserError("请使用 .txt、.srt 或 .json 文件名，或显式指定 --format。")
        choices = None
        if args.choices is not None:
            if kind != "json":
                raise UserError("请用 --format json 查看独立的短句比对结果。")
            if not args.choices.is_file() or args.choices.stat().st_size > 8192:
                raise UserError("短句文件不可用或过长。")
            choices = [v.strip() for v in args.choices.read_text("utf-8-sig").splitlines() if v.strip()]
        from .pipeline import analyse

        if online:
            from .links import load

            Segment(0, None, focus)
            clip = load(args.video, args.start, args.end)
            segment = clip.segment(focus)
            stream = io.BytesIO(clip.data)
        else:
            stream = path.open("rb")
        with stream as source:
            result = analyse(
                source,
                args.lang,
                segment,
                choices=choices,
                correct=not args.no_correct,
                provider=args.provider,
                style=args.style,
                topic=args.topic,
            )
        if online:
            clip.restore_times(result)
        data = render(result, kind)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\r\n") as f:
                f.write(data)
        else:
            sys.stdout.write(data)
        for message in result["warnings"]:
            print(message, file=sys.stderr)
        stats = result["correction"]
        if stats.get("inferred") or stats.get("uncertain"):
            print("字幕含语境推测或存疑片段，使用 JSON 可查看原文与标注。", file=sys.stderr)
    except (UserError, OSError, UnicodeError) as exc:
        print(f"无法完成识别。{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
