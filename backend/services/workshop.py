"""Explicitly published inference examples. No automatic retention of test uploads."""
import base64
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
import wave
from zipfile import ZipFile, BadZipFile

from services.model_paths import resolve_managed_model_path


MEDIA = {"thumb": "thumb.jpg", "result": "result.jpg", "sample": "sample.jpg", "audio": "audio.wav"}


def fingerprint(root, model):
    path = resolve_managed_model_path(root, model.file_path)
    if not path:
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    return [model.model_key, model.version, model.file_path, stat.st_size, stat.st_mtime_ns]


def _path(root, model):
    return Path(root) / "workshop" / f"{int(model.id)}.zip"


def read(root, model, part="info"):
    path = _path(root, model)
    if not path.is_file() or model.status != "0":
        return None
    try:
        with ZipFile(path) as data:
            info = json.loads(data.read("info.json"))
            revision = info.pop("weights")
            if not revision or revision != fingerprint(root, model):
                return None
            if part == "info":
                return info
            return data.read(MEDIA[part])
    except (OSError, BadZipFile, KeyError, ValueError, TypeError):
        return None


def publish(root, model, result, confidence, revision, *, sample=None):
    """Publish only the server-rendered image. Only curated offline demos may include an input."""
    if not result.get("imageBase64") or not result.get("count"):
        raise ValueError("没有可展示的检出结果，未更新样例")
    rendered = base64.b64decode(result["imageBase64"], validate=True)
    publish_example(root, model, rendered, revision, count=int(result["count"]),
                    confidence=confidence, sample=sample)


def publish_example(root, model, rendered, revision, *, caption=None, note=None,
                    count=None, confidence=None, sample=None, audio=None):
    """Store a rendered, curated result. Non-detection tasks need no fictitious hit count."""
    from PIL import Image
    if not revision or revision != fingerprint(root, model) or model.status != "0":
        raise ValueError("模型状态或权重已变更，请重新测试")
    if not count and not (caption or "").strip():
        raise ValueError("缺少实测结果说明")
    if audio is not None:
        if len(audio) > 5 * 1024 * 1024:
            raise ValueError("样例音频过大")
        try:
            with wave.open(BytesIO(audio)) as wav:
                if not 0 < wav.getnframes() <= 60 * wav.getframerate():
                    raise ValueError("音频时长应在 60 秒内")
        except (wave.Error, EOFError) as exc:
            raise ValueError("样例必须为 WAV 格式") from exc
    with Image.open(BytesIO(rendered)) as image:
        image.thumbnail((640, 450))
        thumb = BytesIO()
        image.convert("RGB").save(thumb, "JPEG", quality=86)
    info = dict(weights=revision, count=count, confidence=confidence,
                created=datetime.now(timezone.utc).isoformat(), hasSample=sample is not None,
                caption=caption, note=note, hasAudio=audio is not None)
    target = _path(root, model)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        name = temp.name
    try:
        with ZipFile(name, "w") as data:
            data.writestr("info.json", json.dumps(info, allow_nan=False))
            data.writestr("thumb.jpg", thumb.getvalue())
            data.writestr("result.jpg", rendered)
            if sample is not None:
                data.writestr("sample.jpg", sample)
            if audio is not None:
                data.writestr(MEDIA["audio"], audio)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


# Reviewed inputs are independent of a published inference result. They are
# installed offline only; interactive uploads never enter this collection.
INPUT_TYPES = {
    "sample": "image/jpeg", "pair": "image/jpeg", "inputThumb": "image/jpeg",
    "speech": "audio/wav", "volume": "application/gzip", "text": "application/json",
}


def curated(root, model, part=None):
    path = Path(root) / "workshop" / "inputs" / f"{int(model.id)}.zip"
    try:
        with ZipFile(path) as archive:
            meta = json.loads(archive.read("info.json"))
            if meta["key"] != model.model_key or meta["task"] != model.task:
                return None
            parts = [p for p in INPUT_TYPES if p in meta["parts"] and p in archive.namelist()]
            if part is None:
                return parts
            if part in parts:
                return archive.read(part)
    except (OSError, BadZipFile, KeyError, ValueError, TypeError):
        return None


def catalog_item(root, model):
    info = read(root, model)
    inputs = curated(root, model)
    if not inputs:
        return info
    if not info:
        info = dict(inputOnly=True, caption="测试素材")
    return dict(info, inputs=inputs, hasSample="sample" in inputs or bool(info.get("hasSample")))


def compare_pair(root, model):
    """Run the registered extractor on the two fixed images, never a fallback histogram."""
    import cv2
    import numpy as np

    path = resolve_managed_model_path(root, model.file_path)
    if (model.status != "0" or model.task not in ("person-reid", "vehicle-reid")
            or not path or not path.exists()):
        raise ValueError("重识别权重不可用")

    def extract(part):
        raw = curated(root, model, part)
        if not raw:
            raise ValueError("缺少重识别测试图")
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("测试图无法读取")
        if model.task == "vehicle-reid":
            from services.vehicle_reid_feat import extract_vehicle_embedding
            vec, meta = extract_vehicle_embedding(str(path), img, runtime="python")
            if meta.get("backend") != "vehicle-onnx":
                raise ValueError("车辆模型不可用，未使用降级结果")
        elif model.library == "opencv-reid":
            from inference import extract_reid_embedding
            vec, _, _ = extract_reid_embedding(str(path), raw)
        else:
            from services.strong_reid import extract_strong
            vec, meta = extract_strong(str(path), img, runtime="python")
            if not meta.get("strong"):
                raise ValueError("行人重识别模型不可用")
        vec = np.asarray(vec, dtype=np.float64).ravel()
        norm = np.linalg.norm(vec)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("特征无效")
        return vec / norm

    first, second = extract("sample"), extract("pair")
    return dict(similarity=round(float(first @ second), 4), dimension=int(first.size))
