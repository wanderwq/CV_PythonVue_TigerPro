"""Explicit lineage for standalone detection models. Project releases stay scoped."""
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app

from extensions import db
from services import kyeeai_profiles
from models import AiModel
from models.training import ModelRevision, RevisionDecision, TrainingJob
from services.model_paths import resolve_managed_model_path


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def weight(model):
    path = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], model.file_path)
    if not path or not path.is_file() or model.task != "object-detection" or path.suffix.lower() not in (".pt", ".onnx"):
        raise ValueError("仅支持有本地 PT 或 ONNX 权重的目标检测模型")
    return path


def verify(rev):
    path = weight(rev.model)
    if digest(path) != rev.details.get("sha256"):
        raise ValueError("权重已变化，请先核对原版本文件")
    return path


def candidate_path(rev, *, check_digest=True):
    """Only a job's own immutable training output can serve as a candidate."""
    job = rev.job
    if not job or job.status != "done" or not rev.details.get("sha256"):
        raise ValueError("候选权重尚未就绪")
    hp = job.hyperparams_dict()
    if hp.get("projectId") or hp.get("snapshotId"):
        raise ValueError("项目任务请在项目中心管理")
    root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    ext = Path(job.output_weight_path or "").suffix
    path = root / "training" / "weights" / str(job.id) / ("best" + ext)
    if (ext not in (".onnx", ".pt") or job.output_weight_path != path.relative_to(root).as_posix()
            or not path.is_file() or path.resolve() != path):
        raise ValueError("候选权重缺失或路径异常")
    if check_digest and digest(path) != rev.details["sha256"]:
        raise ValueError("候选权重与训练记录不一致")
    return path


def head_profile(details):
    # These legacy helmet exports predate headProfile. Both were verified by
    # re-exporting all three projection pairs and checking ORT against Torch.
    if details.get("sha256") in {
        "9ebe62eeb8942614ce9bcfbd45f1a6ecaf175f6cfba19fb79560a9efa46f1ed6",
        "c2768f6ebfdd4d80f115fa7984ba893200b6744c35898b9f9cf90e7f1a8bda4e",
    }:
        return dict(key="bm-minor-helmet", width=224, height=224, count=2, names=["未戴安全帽", "佩戴安全帽"])
    return kyeeai_profiles.profile(details)


def candidate_base(rev):
    if rev.model_id or not rev.job or rev.job.output_model_id:
        return False
    if rev.job.framework == "ultralytics" and (rev.job.output_weight_path or "").endswith(".pt"):
        return True
    return bool(head_profile(rev.details) and (rev.job.output_weight_path or "").endswith(".onnx"))


def tracked(ids):
    return db.session.query(ModelRevision.id).filter(ModelRevision.model_id.in_(ids)).first() is not None


def protected_path(relative):
    # Also guard aliases pointing to the same file or its containing directory.
    path = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], relative)
    if not path:
        return False
    paths = db.session.query(AiModel.file_path).filter(
        db.or_(AiModel.public_base.is_(True), AiModel.id.in_(db.session.query(ModelRevision.model_id))))
    for (value,) in paths:
        target = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], value)
        if target and (target == path or path in target.parents):
            return True
    return False


def summaries(rows):
    r = ModelRevision
    refs = db.session.query(r.model_id, r.family, r.number).filter(r.model_id.in_([m.id for m in rows])).all()
    if not refs:
        return {}
    families = {f for _, f, _ in refs}
    counts = dict(db.session.query(r.family, db.func.count(r.id)).filter(r.family.in_(families)).group_by(r.family).all())
    return {mid: dict(family=f, number=n, count=counts[f]) for mid, f, n in refs}


def snapshot(job):
    if not job:
        return {}
    if job.hyperparams_dict().get("projectId") or job.hyperparams_dict().get("snapshotId"):
        raise ValueError("项目任务请使用项目中心的模型版本管理")
    ds = job.dataset
    if not ds:
        raise ValueError("训练数据集记录不存在")
    return dict(dataset=dict(id=ds.id, name=ds.name, train=ds.train_count, val=ds.val_count,
                             classes=ds.class_list(), updated=ds.update_time.isoformat()))


def detection_bases():
    """Offer verified originals without putting shared resources under version management."""
    graphs = {v[0]: sha for sha, v in kyeeai_profiles.GRAPHS.items()}
    rows = AiModel.query.filter(AiModel.model_key.in_(graphs), AiModel.status == "0",
                                AiModel.task == "object-detection", AiModel.library == "ultralytics")
    for model in rows.order_by(AiModel.id):
        if (model.file_path or "").lower().endswith(".onnx"):
            profile = kyeeai_profiles.profile(dict(sha256=graphs[model.model_key]))
            yield dict(value=f"kyeeai:{model.id}", label=model.model_name, group="kyeeai", headProfile=profile,
                       hint=f"{profile['width']}×{profile['height']} · 最多 {profile['count']} 类")


def standalone_head(job, data):
    value = job.base_model
    if not value.startswith("kyeeai:"):
        return
    if "revisionFamily" in data or not value[7:].isdigit():
        raise ValueError("独立基座与调优系列不能同时指定")
    model = db.session.get(AiModel, int(value[7:]))
    if not model or model.status != "0" or model.library != "ultralytics":
        raise ValueError("请选择已启用的 kyeeai 检测模型")
    sha = digest(weight(model))
    base = kyeeai_profiles.profile(dict(sha256=sha))
    if not base or base["key"] != model.model_key:
        raise ValueError("权重与已验证的 kyeeai 模型不一致，无法训练")
    meta = snapshot(job)
    kyeeai_profiles.configure(job, data, base, meta)
    job.set_hyperparams(dict(job.hyperparams_dict(), baseId=model.id, parentDigest=sha,
                             trainingData=meta["dataset"], headProfile=meta["headProfile"]))


def initialize(model, name):
    if not name or len(name) > 100:
        raise ValueError("请输入 1 至 100 字的系列名称")
    if tracked([model.id]):
        raise ValueError("该模型已有版本记录，请刷新")
    job = TrainingJob.query.filter_by(output_model_id=model.id).first()
    sha = digest(weight(model))
    details = dict(snapshot(job), name=name, sha256=sha)
    if job:
        if ModelRevision.query.filter_by(job_id=job.id).first():
            raise ValueError("原任务已有版本记录")
        output = Path(current_app.config["UPLOAD_FOLDER"]) / (job.output_weight_path or "")
        if not output.is_file() or digest(output) != sha:
            raise ValueError("当前权重与原任务产物不一致，无法建立版本")
        details.update(output_info(output))
        if job.framework == kyeeai_profiles.FRAMEWORK:
            hp = job.hyperparams_dict()
            details.update(headProfile=hp["headProfile"], channelMap=hp["channelMap"], baseId=hp["baseId"],
                           parentDigest=hp["parentDigest"], dataset=hp["trainingData"])
    db.session.add(ModelRevision(family=model.id, number=1, model_id=model.id,
                                 job_id=job.id if job else None, details=details))


def add_candidate(job, data, *, authorize):
    family = data["revisionFamily"]
    parent = data.get("parentNumber")
    note = data.get("revisionNote", "")
    if type(family) is not int or not isinstance(note, str) or len(note) > 300:
        raise ValueError("请检查模型系列和调优说明")
    # Lock the series, including the last row, before allocating the next number.
    versions = ModelRevision.query.filter_by(family=family).order_by(ModelRevision.number).with_for_update().all()
    if not versions or versions[-1].number + 1 != data.get("nextNumber"):
        raise ValueError("模型系列已变化，请刷新版本列表后重试")
    meta = dict(snapshot(job), note=note.strip())
    if parent is not None:
        rev = next((v for v in versions if v.number == parent), None)
        if type(parent) is not int or not rev:
            raise ValueError("请选择本系列有效的基座版本")
        if rev.model:
            if not trainable(rev.model, rev.details):
                raise ValueError("请选择启用的 PT 或已验证的 kyeeai 检测模型")
            path = verify(rev)
            job.base_model = rev.model.file_path
        else:
            owner = db.session.get(AiModel, family)
            if not owner or (owner.source_url or "").strip().lower() != "kyeeai" or not candidate_base(rev):
                raise ValueError("候选版本不支持继续微调")
            authorize(rev.job)
            path = candidate_path(rev)
            job.base_model = rev.job.output_weight_path
            meta["parentJobId"] = rev.job_id
        base = head_profile(rev.details)
        if path.suffix.lower() == ".onnx":
            kyeeai_profiles.configure(job, data, base, meta)
        if len(job.base_model) > 128:
            raise ValueError("基座文件路径过长")
        meta["baseHash"] = rev.details["sha256"]
    elif job.base_model not in ("yolo11n.pt", "yolo11s.pt", "yolov8n.pt", "yolov8s.pt", "yolov8m.pt"):
        raise ValueError("换基座训练请选择支持的官方模型")
    db.session.add(ModelRevision(family=family, number=versions[-1].number + 1,
                                 parent_number=parent, job_id=job.id, details=meta))


def check_inputs(job):
    rev = ModelRevision.query.filter_by(job_id=job.id).first()
    if not rev:
        if job.framework != kyeeai_profiles.FRAMEWORK:
            return
        hp = job.hyperparams_dict()
        model = db.session.get(AiModel, hp["baseId"])
        if not model or model.status != "0" or digest(weight(model)) != hp["parentDigest"]:
            raise ValueError("原始检测模型缺失、已停用或权重已变化")
        if snapshot(job)["dataset"] != hp["trainingData"]:
            raise ValueError("数据集已变化，请重新创建任务")
        return weight(model)
    if rev.details["dataset"] != snapshot(job)["dataset"]:
        raise ValueError("建任务后数据集信息已变化，请核对并新建版本")
    if rev.parent_number:
        parent = ModelRevision.query.filter_by(family=rev.family, number=rev.parent_number).one()
        if rev.details.get("parentJobId"):
            if (parent.job_id != rev.details["parentJobId"] or not parent.job
                    or parent.details.get("sha256") != rev.details["baseHash"]
                    or job.base_model != parent.job.output_weight_path):
                raise ValueError("候选基座已变化，请重新创建任务")
            return candidate_path(parent)
        path = verify(parent)
        if job.base_model != parent.model.file_path or parent.model.status != "0":
            raise ValueError("基座路径已更改或模型已停用")
        return path


def output_info(path):
    timestamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).replace(tzinfo=None)
    return dict(sha256=digest(path), produced=timestamp.isoformat())


def record_output(job, path):
    rev = ModelRevision.query.filter_by(job_id=job.id).first()
    if rev:
        details = dict(rev.details, **output_info(path))
        if job.framework == kyeeai_profiles.FRAMEWORK:
            details["bestEpoch"] = job.metrics_dict().get("bestEpoch")
        rev.details = details


def trainable(model, details=None):
    if not model or model.status != "0" or model.library != "ultralytics":
        return False
    ext = Path(model.file_path or "").suffix.lower()
    return ext == ".pt" or (ext == ".onnx" and bool(head_profile(details or {})))


# Training jobs also contain paths, ownership and provider configuration.
# Only pass displayable training options to the version inspector.
DISPLAY_PARAMETERS = (
    "imgsz", "height", "batch", "device", "workers", "patience", "optimizer",
    "lr0", "box_lr", "lrf", "weight_decay", "warmup_epochs", "cos_lr", "freeze",
    "resumeEpoch", "seed", "amp", "mosaic", "close_mosaic", "mixup", "copy_paste",
    "scale", "fliplr", "flipud", "degrees", "translate", "hsv_h", "hsv_s",
    "hsv_v", "perspective", "shear", "erasing",
)


def history(model):
    ref = ModelRevision.query.filter_by(model_id=model.id).first()
    if not ref:
        base = None
        if model.status == "0" and model.model_key in {g[0] for g in kyeeai_profiles.GRAPHS.values()}:
            try:
                base = kyeeai_profiles.profile(dict(sha256=digest(weight(model))))
            except (OSError, ValueError):
                pass
        return dict(name=model.model_name, versions=[], decisions=[], headProfile=base)
    rows = ModelRevision.query.filter_by(family=ref.family).order_by(ModelRevision.number.desc()).all()
    versions = []
    for rev in rows:
        m, job = rev.model, rev.job
        item = dict(rev.details, number=rev.number, parent=rev.parent_number, modelId=rev.model_id,
                    jobId=rev.job_id, modelName=m.model_name if m else None,
                    registered=m.create_time.isoformat() if m else None,
                    enabled=bool(m and m.status == "0"), original=m.version if m else None,
                    format=Path((m.file_path if m else job.output_weight_path) or "").suffix[1:].upper(),
                    trainable=trainable(m, rev.details), headProfile=head_profile(rev.details))
        if job:
            hp = job.hyperparams_dict()
            latest = job.metrics_dict().get("latest") or {}
            item.update(jobName=job.job_name, status=job.status, base=job.base_model,
                        started=job.create_time.isoformat(), epoch=job.current_epoch, epochs=job.total_epochs,
                        framework=job.framework, validation=latest.get("metrics/mAP50(B)"),
                        parameters={k: hp[k] for k in DISPLAY_PARAMETERS if hp.get(k) is not None})
            snapshot_data = item.get("dataset") or {}
            if snapshot_data.get("id"):
                item["datasetAvailable"] = bool(job.dataset and job.dataset.id == snapshot_data["id"]
                                                and job.dataset.format != "import")
                if item["datasetAvailable"] and snapshot_data.get("updated"):
                    item["datasetChanged"] = job.dataset.update_time.isoformat() != snapshot_data["updated"]
        test = item.get("test")
        if test and test.get("f1") is None and all(k in test for k in ("TP", "FP", "FN")):
            hits = 2 * test["TP"]
            item["test"] = dict(test, f1=hits / max(1, hits + test["FP"] + test["FN"]))
        versions.append(item)
    decisions = RevisionDecision.query.filter_by(family=ref.family).order_by(RevisionDecision.id.desc()).all()
    return dict(family=ref.family, name=rows[-1].details["name"], versions=versions,
                decisions=[dict(number=d.number, reason=d.reason, actor=d.actor, time=d.created.isoformat())
                           for d in decisions])
