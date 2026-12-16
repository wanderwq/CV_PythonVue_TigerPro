"""Explicitly published inference examples. No automatic retention of test uploads."""
import base64
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile, BadZipFile

from services.model_paths import resolve_managed_model_path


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
            return data.read({"thumb": "thumb.jpg", "result": "result.jpg", "sample": "sample.jpg"}[part])
    except (OSError, BadZipFile, KeyError, ValueError, TypeError):
        return None


def publish(root, model, result, confidence, revision, *, sample=None):
    """Publish only the server-rendered image. Only curated offline demos may include an input."""
    from PIL import Image
    if not revision or revision != fingerprint(root, model) or model.status != "0":
        raise ValueError("模型状态或权重已变更，请重新测试")
    if not result.get("imageBase64") or not result.get("count"):
        raise ValueError("没有可展示的检出结果，未更新样例")
    rendered = base64.b64decode(result["imageBase64"], validate=True)
    with Image.open(BytesIO(rendered)) as image:
        image.thumbnail((640, 450))
        thumb = BytesIO()
        image.convert("RGB").save(thumb, "JPEG", quality=86)
    info = dict(weights=revision, count=int(result["count"]), confidence=confidence,
                created=datetime.now(timezone.utc).isoformat(), hasSample=sample is not None)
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
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
