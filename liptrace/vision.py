"""Local face detection, lip alignment and motion checks. No tracking IDs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
import onnxruntime as ort

from .assets import asset

# Approximate correspondences to the eight stable landmarks used by the
# upstream FAN preprocessing. The patch is centred on both lip contours.
STABLE = [6, 2, 33, 133, 362, 263, 61, 291]
REFERENCE = [28, 33, 36, 39, 42, 45, 48, 54]
MOUTH = [61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91, 78, 81, 13, 311, 308, 402, 14, 178]


@dataclass(slots=True)
class Observation:
    patch: np.ndarray
    opening: float
    width: float
    yaw: float
    x: float
    y: float
    scale: float
    multiple: bool
    sharpness: float


def square_crop(image, face):
    x, y, w, h, lx, ly, rx, ry = (float(q) for q in face[:8])
    angle = math.degrees(math.atan2(ry - ly, rx - lx))
    centre = (x + w / 2, y + h * 0.48)
    matrix = cv2.getRotationMatrix2D(centre, angle, 256 / (1.5 * max(w, h)))
    matrix[:, 2] += 128 - np.array(centre)
    crop = cv2.warpAffine(image, matrix, (256, 256), borderMode=cv2.BORDER_REPLICATE)
    return crop, cv2.invertAffineTransform(matrix)


class Tracker:
    def __init__(self):
        cv2.setNumThreads(1)
        ort.disable_telemetry_events()
        # OpenCV's Windows filename loader can reject Unicode paths. Let Python
        # open the verified ONNX file and pass the model bytes to the same DNN.
        yunet = np.frombuffer(asset("yunet.onnx").read_bytes(), dtype=np.uint8)
        self.detector = cv2.FaceDetectorYN.create("onnx", yunet, [], (320, 320), 0.65, 0.3)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.mesh = ort.InferenceSession(
            str(asset("landmarks.onnx")), opts, providers=["CPUExecutionProvider"]
        )
        self.ref = np.load(asset("mean_face.npy"), allow_pickle=False)[REFERENCE].astype(np.float32)

    def detect(self, image):
        h, w = image.shape[:2]
        size = min(1.0, 512 / max(w, h))
        if size < 1.0:
            small = cv2.resize(image, (round(w * size), round(h * size)), interpolation=cv2.INTER_LINEAR)
        else:
            small = image
        self.detector.setInputSize((small.shape[1], small.shape[0]))
        _, faces = self.detector.detect(small)
        if faces is None or not len(faces):
            return None, False
        area = faces[:, 2] * faces[:, 3]
        index = int(np.argmax(area))
        face = faces[index, :14] / size
        distinct = (area > 0.12 * area[index]) & (faces[:, 14] > 0.72)
        return face, bool(distinct.sum() > 1)

    def observe(self, image):
        face, multiple = self.detect(image)
        if face is None or min(face[2:4]) < 28:
            return None
        crop, inverse = square_crop(image, face)
        rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        points, confidence = self.mesh.run(["Identity", "Identity_1"], {"input_12": rgb[None]})
        if confidence.item() < 0 or not np.all(np.isfinite(points)):
            return None
        mesh = points.reshape(-1, 3)[:, :2]
        points = cv2.transform(mesh[None], inverse)[0].astype(np.float32)
        left, right = points[[61, 291]]
        width = float(np.linalg.norm(left - right))
        mouth = points[MOUTH].mean(axis=0)
        height, pixels = image.shape[:2]
        if (
            width < 10
            or not 0 <= mouth[0] < pixels
            or not 0 <= mouth[1] < height
            or np.min(points[MOUTH]) < -1
            or np.max(points[MOUTH] - [pixels, height]) > 1
        ):
            return None
        matrix, _ = cv2.estimateAffinePartial2D(points[STABLE], self.ref, method=cv2.LMEDS)
        if matrix is None:
            return None
        # Fold reference-space centre cropping into the affine warp to avoid
        # a full-frame copy. Coordinates here are in original video pixels.
        matrix[:, 2] = 44 - matrix[:, :2] @ mouth
        patch = cv2.warpAffine(
            image, matrix, (88, 88), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        opening = float(np.linalg.norm(points[13] - points[14]) / width)
        eye_line = points[263] - points[33]
        yaw = abs(float((points[1] - points[[33, 263]].mean(axis=0)) @ eye_line)) / max(
            1.0, float(eye_line @ eye_line)
        )
        return Observation(
            gray,
            opening,
            width,
            yaw,
            float(mouth[0] / pixels),
            float(mouth[1] / height),
            float(width / pixels),
            multiple,
            float(cv2.Laplacian(gray[24:65, 15:73], cv2.CV_32F).var()),
        )


@lru_cache(maxsize=1)
def tracker():
    # The service serialises inference, since FaceDetectorYN owns mutable state.
    return Tracker()


def motion_series(samples: list[Observation]):
    aperture = np.array([s.opening for s in samples])
    centre = np.stack([s.patch[30:59:2, 20:69:2] for s in samples]).astype(np.float32)
    # Remove uniform illumination shifts, then compare against a short lag.
    centre -= centre.mean(axis=(1, 2), keepdims=True)
    delta = np.abs(centre[2:] - centre[:-2]).mean(axis=(1, 2))
    return aperture, delta


def motion(samples: list[Observation]):
    aperture, delta = motion_series(samples)
    opening_span = float(np.percentile(aperture, 95) - np.percentile(aperture, 5))
    residual = float(np.percentile(delta, 80)) if len(delta) else 0.0
    return opening_span, residual
