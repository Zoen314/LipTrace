import io
from fractions import Fraction
from types import SimpleNamespace

import av
import numpy as np
import pytest

from liptrace.assets import UserError
from liptrace.video import Segment, container_type, opened, oriented, preview, sampled, validate_size


@pytest.mark.parametrize(
    "args",
    [
        (-1,),
        (float("nan"),),
        (0, float("inf")),
        (9, 9.3),
        (1, 302),
        (0, 1, (0, 0, 2, 0.99)),
        (0, 1, (0.6, 0.1, 0.5, 0.9)),
        (0, 1, (0,)),
        (0, 1, (0, 0.1, 0.8, float("nan"))),
    ],
)
def test_reject_invalid_ranges(args):
    with pytest.raises(UserError):
        Segment(*args)


@pytest.mark.parametrize("data", [b"", b"#EXTM3U\n", b"file:///example", b"RIFF\x00\x00\x00\x00WAVE"])
def test_no_manifest_or_audio_only_container(data):
    with pytest.raises(UserError):
        container_type(data)


def test_wrong_dimensions_and_truncation():
    for size in [(14, 180), (5000, 512), (4096, 4096)]:
        with pytest.raises(UserError):
            validate_size(*size)
    with pytest.raises(UserError), opened(io.BytesIO(b"\0\0\0\x20ftypisom")):
        pytest.fail("truncated MP4 accepted")


def timeline(times, start=0, end=None, rate=25, first_pts=0):
    frames = [SimpleNamespace(time=t + first_pts / 1000) for t in times]
    container = SimpleNamespace(decode=lambda stream: iter(frames))
    track = SimpleNamespace(
        average_rate=rate, start_time=first_pts, time_base=Fraction(1, 1000), duration=None
    )
    return [f.time if f else None for f in sampled(container, track, Segment(start, end), lambda: None)]


@pytest.mark.parametrize("rate", [15, 24, 25, 30, 50, 60])
def test_resampling_respects_pts_and_origin(rate):
    times = [i / rate for i in range(rate * 2)]
    values = timeline(times, 0.48, 1.48, rate, 900)
    assert len(values) == 25
    for i, actual in enumerate(values):
        assert abs(actual - (0.9 + 0.48 + i / 25)) <= 0.5 / rate + 1e-6


def test_vfr_gaps_are_missing_and_duplicate_pts_skipped():
    values = timeline([0, 0.02, 0.08, 0.08, 0.115, 0.16, 1.20, 1.24])
    assert values[:5] == [0, 0.02, 0.08, 0.115, 0.16]
    assert values[15:22] == [None] * 7
    assert values[-2:] == [1.20, 1.24]


def test_display_rotation_precedes_person_crop():
    image = np.zeros((100, 160, 3), np.uint8)
    image[:, 80:, :] = 200
    source = av.VideoFrame.from_ndarray(image, format="bgr24")
    frame = SimpleNamespace(width=160, height=100, rotation=90, reformat=source.reformat)
    result = oriented(frame, (0, 0, 1, 0.5))
    assert result.shape == (80, 100, 3)
    assert np.all(result == 200)


def test_preview_roundtrip_video_only():
    source = io.BytesIO()
    with av.open(source, mode="w", format="avi") as out:
        stream = out.add_stream("mjpeg", rate=30)
        stream.width, stream.height, stream.pix_fmt = 128, 96, "yuvj420p"
        for i in range(30):
            frame = av.VideoFrame.from_ndarray(np.full((96, 128, 3), i * 5, np.uint8), format="bgr24")
            frame.pts = i
            out.mux(stream.encode(frame))
        out.mux(stream.encode())
    converted = preview(source, lambda: None)
    with opened(io.BytesIO(converted)) as (container, track):
        assert not container.streams.audio
        assert track.codec_context.name == "h264"
        assert len(list(container.decode(track))) == 25
