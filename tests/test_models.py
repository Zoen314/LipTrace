import io
import shutil

import av
import numpy as np
import pytest

from liptrace import assets
from liptrace.assets import UserError
from liptrace.pipeline import analyse
from liptrace.video import Segment
from liptrace.vision import Tracker

pytestmark = pytest.mark.models


def encode(images):
    out = io.BytesIO()
    with av.open(out, mode="w", format="mp4") as muxer:
        stream = muxer.add_stream("libx264", rate=25, options={"preset": "ultrafast", "crf": "12"})
        stream.width, stream.height, stream.pix_fmt = images[0].width, images[0].height, "yuv420p"
        for i, frame in enumerate(images):
            f = av.VideoFrame.from_ndarray(frame.to_ndarray(format="bgr24"), format="bgr24")
            f.pts = i
            muxer.mux(stream.encode(f))
        muxer.mux(stream.encode())
    return out


def test_tracker_with_unicode_model_path(installed, tmp_path, monkeypatch):
    root = tmp_path / "包含 中文和空格"
    root.mkdir()
    for filename in ("yunet.onnx", "landmarks.onnx", "mean_face.npy"):
        shutil.copyfile(assets.asset(filename), root / filename)
    monkeypatch.setattr(assets, "MODELS", root)
    detector = Tracker()
    with av.open(str(installed / "zh.mp4")) as src:
        assert any(detector.observe(f.to_ndarray(format="bgr24")) for f in src.decode(video=0))


def test_motionless_images_rejected(installed):
    with av.open(str(installed / "zh.mp4")) as src:
        still = next(src.decode(video=0))
    with pytest.raises(UserError, match="唇动"):
        analyse(encode([still] * 30))
    blue = av.VideoFrame.from_ndarray(np.zeros((240, 320, 3), np.uint8), format="bgr24")
    with pytest.raises(UserError, match="人脸"):
        analyse(encode([blue] * 30))


def test_multiple_people_require_selection(installed):
    with av.open(str(installed / "zh.mp4")) as src:
        frames = [f.to_ndarray(format="bgr24") for f in src.decode(video=0)]
    two = encode([av.VideoFrame.from_ndarray(np.hstack((f, f)), format="bgr24") for f in frames])
    with pytest.raises(UserError, match="多张人脸"):
        analyse(two)
    result = analyse(two, segment=Segment(0, None, (0, 0, 0.5, 1)))
    assert result["coverage"] > 0.85 and result["segments"]


def test_news_model_executes_on_unseen_format(installed):
    with (installed / "zh.mp4").open("rb") as clip:
        result = analyse(clip, "news")
    assert result["lang"] == "news" and result["segments"][0]["text"]


def test_pause_does_not_create_an_intro(installed):
    with av.open(str(installed / "zh.mp4")) as src:
        frames = list(src.decode(video=0))
    padded = encode([frames[0]] * 75 + frames + [frames[-1]] * 75)
    result = analyse(padded)
    assert result["segments"][0]["start"] >= 2.5
    assert result["segments"][-1]["end"] < 10.7
    assert "祝愿" in result["segments"][0]["text"]
