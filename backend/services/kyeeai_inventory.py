"""Read-only weight inventory. Build offline with python -m services.kyeeai_inventory."""
import ast
import json
import math
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from extensions import db
from models import AiModel
from models.training import TrainingJob
from services import model_versions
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


def inspect_pt(path, sha, trusted):
    # A database source label alone must never authorize loading a pickle.
    if sha not in trusted:
        raise ValueError("Unapproved PT digest")
    from ultralytics import YOLO
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "snapshot.pt"
        shutil.copyfile(path, copy)
        if model_versions.digest(copy) != sha:
            raise ValueError("PT changed before loading")
        net = YOLO(str(copy), task="detect").model
    size = net.args.get("imgsz")
    if isinstance(size, int):
        size = [size, size]
    return dict(paramCount=sum(p.numel() for p in net.parameters()),
                input=" × ".join(map(str, size[::-1])) if size else None,
                dtype=str(next(net.parameters()).dtype).removeprefix("torch.").upper(),
                names=_labels(net.names), rawNames=[])


def build(trusted):
    target = index_path()
    target.parent.mkdir(exist_ok=True, parents=True)
    index = dict(scannedAt=datetime.now(timezone.utc).isoformat(), models={})
    failed = []
    for model in models():
        try:
            path = model_versions.weight(model)
            stamp = _stamp(path)
            sha = model_versions.digest(path)
            info = (inspect_onnx(path, sha, model.model_key) if path.suffix.lower() == ".onnx"
                    else inspect_pt(path, sha, trusted))
            if stamp != _stamp(path):
                raise ValueError("Weight changed during inspection")
            index["models"][str(model.id)] = dict(stamp=stamp, key=model.model_key, sha=sha, info=info)
        except Exception as exc:
            failed.append((model.id, type(exc).__name__))
    if failed:
        raise RuntimeError(f"Incomplete scan, keeping previous inventory. Check {failed}")
    with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False, encoding="utf-8") as tmp:
        json.dump(index, tmp, ensure_ascii=False)
    os.replace(tmp.name, target)
    return len(index["models"])


def read_index():
    try:
        return json.loads(index_path().read_text(encoding="utf-8"))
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
        if entry and entry["sha"] == v.get("sha256"):
            info = entry["info"]
            v["weightParameters"] = dict(paramCount=info["paramCount"], input=info["input"])
    return history


def inventory(mid=None, training=False):
    index = read_index()
    root = current_app.config["UPLOAD_FOLDER"]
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
        path = resolve_managed_model_path(root, m.file_path)
        try:
            if not path or not path.is_file():
                item["warning"] = "权重缺失"
                continue
            stamp = _stamp(path)
        except OSError:
            item["warning"] = "文件不可读"
            continue
        item["fileSize"] = stamp[2]
        if not cached or cached["key"] != m.model_key or cached["stamp"] != stamp:
            item["warning"] = "待重新统计"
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
    parser.add_argument("--trusted-pt", action="append", default=[], help="Reviewed local PT SHA-256 (repeatable)")
    app = Flask("inventory")
    app.config.from_object(Config)
    db.init_app(app)
    with app.app_context():
        print("Indexed", build(set(parser.parse_args().trusted_pt)), "models")
