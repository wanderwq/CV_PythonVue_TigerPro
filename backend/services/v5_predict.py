"""A short-lived CPU process for trusted project exports. No HTTP, database or user uploads."""
import hashlib
import io
import json
from pathlib import Path
import resource
import sys


def infer(spec):
    import cv2
    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    from services.se5_detection import _predict
    cv2.setNumThreads(1)
    model = Path(spec["model"])
    image = Path(spec["image"])
    if model.is_symlink() or image.is_symlink():
        raise ValueError
    with model.open("rb") as f:
        data = f.read(128 * 1024 * 1024 + 1)
    with image.open("rb") as f:
        raw = f.read(12 * 1024 * 1024 + 1)
    if (len(data) > 128 * 1024 * 1024 or len(raw) > 12 * 1024 * 1024
            or hashlib.sha256(data).hexdigest() != spec["modelHash"]
            or hashlib.sha256(raw).hexdigest() != spec["imageHash"]):
        raise ValueError
    with Image.open(io.BytesIO(raw)) as im:
        if im.width * im.height > 40_000_000:
            raise ValueError
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if frame is None:
        raise ValueError
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session = ort.InferenceSession(data, opts, providers=["CPUExecutionProvider"])
    x, = session.get_inputs()
    y, = session.get_outputs()
    if (x.shape != [1, 3, 640, 640] or y.shape != [1, 4+spec["classes"], 8400]
            or x.type != y.type or x.type != "tensor(float)"):
        raise ValueError
    rows = _predict(session, frame, spec["threshold"], .7, input_name=x.name)
    return dict(items=rows, height=frame.shape[0], width=frame.shape[1])


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (12, 15))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    # The isolated 8081 runner mounts CPU-only inference wheels read-only here.
    if Path(__file__).resolve().parent.parent == Path("/app/backend") and Path("/preview-cpu").is_dir():
        sys.path.insert(0, "/preview-cpu")
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    print(json.dumps(infer(json.load(sys.stdin)), allow_nan=False))
