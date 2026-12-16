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
