"""Prepare silent examples from the upstream, publicly released VSR demo.

The centre crop excludes the side inset and all printed text. The model has
no transcripts or demo-specific paths in its inference interface.
"""

import hashlib
import sys
from pathlib import Path

import av

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from liptrace.assets import DEMOS

SOURCE = "https://raw.githubusercontent.com/mpc001/Visual_Speech_Recognition_for_Multiple_Languages/5e1405db0ae816509fb312f9a578724c2e0de0c7/doc/vsr_1.gif"
DIGEST = "3f75558caa6351db655e923a938edf54a540948028998843eaeb2f9c0287064c"


def prepare(path: Path, folder=DEMOS):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            raise ValueError("上游示例文件的 SHA-256 不匹配。")
    folder.mkdir(parents=True, exist_ok=True)
    for lang, lo, hi in [("en", 0, 220), ("zh", 221, 399)]:
        tmp = folder / f"{lang}.part"
        with av.open(str(path)) as src, av.open(str(tmp), "w", format="mp4") as out:
            track = out.add_stream("libx264", rate=25, options={"crf": "15", "preset": "fast"})
            track.width, track.height, track.pix_fmt = 312, 252, "yuv420p"
            for i, frame in enumerate(src.decode(video=0)):
                if i < lo:
                    continue
                if i >= hi:
                    break
                data = frame.to_ndarray(format="rgb24")[:252, 128:440]
                cropped = av.VideoFrame.from_ndarray(data.copy(), format="rgb24")
                cropped.pts = i - lo
                out.mux(track.encode(cropped))
            out.mux(track.encode())
        tmp.replace(folder / f"{lang}.mp4")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
