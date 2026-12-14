from types import SimpleNamespace

import numpy as np

from liptrace.pipeline import active_ranges, contiguous, fill_short_gaps, segment_quality, split_windows


def observed(t=0, x=0.5):
    return SimpleNamespace(x=x, y=0.6, scale=0.12, opening=0.12, patch=np.full((88, 88), t, np.uint8))


def test_continuity_breaks_on_lost_track_or_jump():
    seq = [None, observed(), None, observed(), observed(x=0.95)] + [None] * 5 + [observed()]
    assert list(contiguous(seq)) == [(1, 4), (4, 5), (10, 11)]


def test_short_gaps_interpolated_without_stretching():
    a = fill_short_gaps([None, observed(10), None, None, observed(100), None])
    assert list(a[:, 0, 0]) == [10, 10, 40, 70, 100, 100]


def test_long_windows_cover_run_without_repetition():
    for size in (190, 265):
        for length in [size - 1, size, size + 1, 2 * size, 1024]:
            sample = [observed()] * length
            indices = [(i, j) for i, j in split_windows(sample, 0, length, size)]
            assert [f for i, j in indices for f in range(i, j)] == list(range(length))
            assert all(12 <= j - i <= size for i, j in indices)


def test_static_image_fails_motion_gate():
    assert segment_quality([observed()] * 60) is None


def test_isolate_speech_across_prolonged_pauses():
    quiet = [observed() for _ in range(65)]
    speech = [observed() for _ in range(45)]
    for i, obs in enumerate(speech):
        obs.opening = 0.15 if i % 2 == 0 else 0.06
    clips = quiet + speech + quiet + speech + quiet
    intervals = list(active_ranges(clips, 0, len(clips)))
    assert len(intervals) == 2
    assert 58 <= intervals[0][0] <= 65 and 110 <= intervals[0][1] <= 116
    assert 169 <= intervals[1][0] <= 175 and 220 <= intervals[1][1] <= 226
    assert not list(active_ranges(quiet, 0, len(quiet)))
    short = speech + quiet[:10] + speech
    assert list(active_ranges(short, 0, len(short))) == [(0, len(short))]
