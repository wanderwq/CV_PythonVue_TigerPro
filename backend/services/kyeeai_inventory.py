"""Incrementally synchronize kyeeai weight metadata without loading models."""
import ast
import json
import logging
import math
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from extensions import db
from models import AiModel
from models.training import TrainingJob
from services import model_versions
from services.pt_metadata import inspect_pt
from services.model_paths import resolve_managed_model_path


def models():
    return AiModel.query.filter(db.func.lower(db.func.trim(AiModel.source_url)) == "kyeeai").order_by(AiModel.id)


def index_path():
    return Path(current_app.config["UPLOAD_FOLDER"]).parent / "runtime/kyeeai-parameters.json"


def _stamp(path):
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _labels(names):
    if isinstance(names, dict):
        names = [value for key, value in sorted(names.items(), key=lambda pair: int(pair[0]))]
    if not isinstance(names, (list, tuple)) or not all(isinstance(s, str) for s in names):
        raise ValueError("Invalid output labels")
    return list(names)


def inspect_onnx(path, sha, key):
    import onnx
    from services import se5_detection as se

    graph = onnx.load(str(path), load_external_data=False)
    meta = {prop.key: prop.value for prop in graph.metadata_props}
    raw = _labels(ast.literal_eval(meta.get("names", "[]")))
    if key == "bm-coal-other-v1":
        key = se.cascade.COAL
    labels = se.LABELS.get(key) if se.DIGESTS.get(key) == sha else None
    names = list(labels) if labels and len(labels) == len(raw) else raw

    def shape(tensor):
        return [d.dim_value or d.dim_param or "?" for d in tensor.type.tensor_type.shape.dim]

    inp = graph.graph.input[0]
    dims = shape(inp)
    return dict(paramCount=sum(math.prod(t.dims) for t in graph.graph.initializer),
                input=" × ".join(map(str, dims[-1:-3:-1])) if len(dims) == 4 else None,
                dtype=onnx.TensorProto.DataType.Name(inp.type.tensor_type.elem_type),
                inputShape=dims, outputShapes=[shape(t) for t in graph.graph.output],
                names=names, rawNames=raw if names != raw else [],
                opset=next((v.version for v in graph.opset_import if v.domain in ("", "ai.onnx")), None))


def _matches(entry, model, stamp):
    return (isinstance(entry, dict) and entry.get("key") == model.model_key
            and entry.get("path") == model.file_path and entry.get("stamp") == stamp)


def _snapshot(model):
    path = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], model.file_path)
    if not path or not path.is_file():
        return None, None
    return path, _stamp(path)


def _refresh(model, previous):
    path, stamp = _snapshot(model)
    if not path or path.suffix.lower() not in (".onnx", ".pt"):
        return None
    if _matches(previous, model, stamp) and (previous.get("info") or previous.get("retryAt", 0) > time.time()):
        return previous
    entry = dict(stamp=stamp, key=model.model_key, path=model.file_path)
    try:
        sha = model_versions.digest(path)
        if path.suffix.lower() == ".onnx":
            info = inspect_onnx(path, sha, model.model_key)
        else:
            info = inspect_pt(path)
            info["names"] = _labels(info["names"])
        # Catch invalid metadata (e.g. broken Unicode) before publishing other records.
        json.dumps(info, ensure_ascii=False, allow_nan=False).encode()
        entry.update(sha=sha, info=info)
    except Exception as exc:
        logging.warning("Cannot inspect model %s (%s)", model.id, type(exc).__name__)
        entry.update(warning="权重解析失败，稍后自动重试", retryAt=time.time() + 300)
    # A replacement while reading must not be published under the old identity.
    return entry if _stamp(path) == stamp else None


def build(force=False):
    import fcntl

    target = index_path()
    target.parent.mkdir(exist_ok=True, parents=True)
    with target.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = read_index()
        previous = old.get("models", {})
        entries = {}
        for model in models():
            key = str(model.id)
            try:
                entry = _refresh(model, None if force else previous.get(key))
            except (OSError, RuntimeError, ValueError) as exc:
                logging.warning("Cannot read model %s (%s)", model.id, type(exc).__name__)
                continue
            if entry:
                entries[key] = entry
        if not force and entries == old.get("models"):
            return 0
        index = dict(scannedAt=datetime.now(timezone.utc).isoformat(), models=entries)
        tmp = tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8")
        try:
            with tmp:
                json.dump(index, tmp, ensure_ascii=False)
            os.replace(tmp.name, target)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return sum(entries.get(k) != previous.get(k) for k in entries.keys() | previous.keys())


def read_index():
    try:
        index = json.loads(index_path().read_text(encoding="utf-8"))
        return index if isinstance(index, dict) and isinstance(index.get("models"), dict) else {}
    except (OSError, ValueError):
        return {}


def attach_parameters(history):
    """Only fill a revision from the exact artifact it records."""
    registered = [v for v in history["versions"] if v.get("modelId")]
    if not registered:
        return history
    cached = read_index().get("models", {})
    for v in registered:
        entry = cached.get(str(v["modelId"]))
        if entry and entry.get("info") and entry.get("sha") == v.get("sha256"):
            info = entry["info"]
            v["weightParameters"] = dict(paramCount=info["paramCount"], input=info["input"])
    return history


def inventory(mid=None, training=False):
    index = read_index()
    query = models()
    if mid is not None:
        query = query.filter(AiModel.id == mid)
    entries = query.all()
    jobs = {}
    if training and entries:
        for job in TrainingJob.query.filter(TrainingJob.output_model_id.in_([m.id for m in entries]),
                                            TrainingJob.status == "done").order_by(TrainingJob.id):
            jobs[job.output_model_id] = job
    rows = []
    for m in entries:
        item = dict(id=m.id, modelKey=m.model_key, modelName=m.model_name, version=m.version,
                    category=m.category, status=m.status, format=Path(m.file_path or "").suffix[1:].upper())
        rows.append(item)
        cached = index.get("models", {}).get(str(m.id))
        try:
            path, stamp = _snapshot(m)
        except (OSError, RuntimeError, ValueError):
            item["warning"] = "文件不可读"
            continue
        if not path:
            item["warning"] = "权重缺失"
            continue
        item["fileSize"] = stamp[2]
        if path.suffix.lower() not in (".onnx", ".pt"):
            item["warning"] = "仅支持 ONNX 和 PT 权重"
            continue
        if not _matches(cached, m, stamp):
            item["warning"] = "等待自动统计"
            continue
        if not cached.get("info"):
            item["warning"] = cached.get("warning", "等待自动统计")
            continue
        item.update(cached["info"])
        job = jobs.get(m.id)
        if job:
            hp = job.hyperparams_dict()
            item["training"] = dict(jobId=job.id, epochs=job.current_epoch, datasetId=job.dataset_id,
                                    parameters={k: hp[k] for k in model_versions.DISPLAY_PARAMETERS if k in hp})
    return dict(rows=rows, scannedAt=index.get("scannedAt"))


if __name__ == "__main__":
    import argparse
    from flask import Flask
    from config import Config

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Reinspect even unchanged files")
    app = Flask("inventory")
    app.config.from_object(Config)
    db.init_app(app)
    with app.app_context():
        print("Changed records:", build(force=parser.parse_args().force))
