import json

from liptrace.__main__ import main, render, srt_stamp


def test_cli_video_link_restores_timeline_without_sending_source(monkeypatch, capsys, tmp_path):
    from liptrace import links, pipeline

    calls = []

    def load(value, start, end):
        calls.append((value, start, end))
        return links.Clip(b"data", "video.mp4", "video/mp4", 60, 62.5, 65)

    def analyse(source, lang, segment, **options):
        assert source.read() == b"data"
        assert (segment.start, segment.end) == (2.5, 5)
        assert not options["correct"] and "source" not in options
        return {
            "start": 2.5,
            "end": 5,
            "segments": [{"start": 2.5, "end": 4, "text": "测试", "cues": [{"at": 3.25}]}],
            "correction": {},
            "warnings": [],
        }

    monkeypatch.setattr(links, "load", load)
    monkeypatch.setattr(pipeline, "analyse", analyse)
    url = "https://b23.tv/example?t=62.5"
    assert main([url, "--end", "65", "--no-correct", "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["start"] == 62.5 and out["end"] == 65
    assert out["segments"][0]["cues"][0]["at"] == 63.25 and "b23.tv" not in str(out)
    assert main(["--url", "av123", "--start", "62.5", "--no-correct", "--format", "srt"]) == 0
    assert "00:01:02,500 --> 00:01:04,000" in capsys.readouterr().out
    taken = tmp_path / "existing.srt"
    taken.write_bytes(b"x")
    assert main([url, "-o", str(taken)]) == 2
    assert calls == [(url, None, 65), ("av123", 62.5, None)]


def test_text_and_subtitle_export():
    report = {
        "segments": [
            {"start": 4.12, "end": 6.76, "text": " 大家好 "},
            {"start": 7, "end": 8, "text": " "},
            {"start": 9, "end": 10, "text": "谢谢"},
        ]
    }
    assert render(report, "txt") == "大家好\n谢谢\n"
    assert render(report, "srt") == (
        "1\n00:00:04,120 --> 00:00:06,760\n大家好\n\n2\n00:00:09,000 --> 00:00:10,000\n谢谢\n"
    )
    assert json.loads(render(report, "json")) == report
    assert srt_stamp(3661.257) == "01:01:01,257"


def test_command_does_not_overwrite(tmp_path, capsys):
    path = tmp_path / "test.mp4"
    path.write_bytes(b"test")
    output = tmp_path / "exists.txt"
    output.write_text("keep", encoding="utf8")
    assert main([str(path), "-o", str(output)]) == 2
    assert "已存在" in capsys.readouterr().err
    assert output.read_text("utf8") == "keep"


def test_cli_correction_defaults_and_opt_out(tmp_path, monkeypatch, capsys):
    from liptrace import pipeline

    video = tmp_path / "video.mp4"
    video.write_bytes(b"mock")

    def mocked(source, lang, segment, *, choices, correct, provider, style, topic):
        if provider == "deepseek" and correct:
            return {
                "segments": [{"text": "在线校对稿" + style + topic}],
                "correction": {"inferred": int(style == "meaning")},
                "warnings": [],
            }
        return {
            "segments": [{"text": "校对稿" if correct else "识别稿"}],
            "correction": {},
            "warnings": [],
        }

    monkeypatch.setattr(pipeline, "analyse", mocked)
    assert main([str(video)]) == 0
    assert capsys.readouterr().out.strip() == "校对稿"
    assert main([str(video), "--no-correct"]) == 0
    assert capsys.readouterr().out.strip() == "识别稿"
    assert main([str(video), "--provider", "deepseek"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "在线校对稿meaning" and "推测" in captured.err
    assert main([str(video), "--provider", "deepseek", "--topic", "毕业典礼"]) == 0
    assert capsys.readouterr().out.strip() == "在线校对稿meaning毕业典礼"
    assert main([str(video), "--provider", "deepseek", "--style", "literal"]) == 0
    assert capsys.readouterr().out.strip() == "在线校对稿literal"
    assert main([str(video), "--topic", "无关资料"]) == 2
    assert "只适用于" in capsys.readouterr().err
    assert main([str(video), "--provider", "deepseek", "--no-correct"]) == 0
    assert capsys.readouterr().out.strip() == "识别稿"
