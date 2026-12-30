"""模型训练接口 /api/ai/training。"""
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Blueprint, request, jsonify, current_app, send_file
from werkzeug.utils import secure_filename

from extensions import db
from models.training import TrainingDataset, TrainingJob
from services import image_detection, asset_access as access
from services import customer_policy
from security import permission_required, login_required
from services.releases import job_inputs
from services.kyeeai_profiles import FRAMEWORK as HEAD_TRAINING
from services.training import (
    build_yolo_dataset,
    build_dataset_unified,
    write_data_yaml,
    detect_dataset_format,
    extract_zip_dataset,
    scan_dataset_structure,
    DATASET_FORMATS,
    get_format_specs_list,
    is_allowed_import_path,
    request_cancel,
    clear_cancel,
    validate_model,
    test_predict,
    export_model,
    deploy_to_ai_model,
    read_metrics_history,
    parse_results_csv,
    IMG_EXTENSIONS,
    list_base_models,
    badminton_deploy_defaults,
    normalize_train_hyperparams,
    resume_checkpoint,
    training_workers,
)
from services.dataset_annotation import (
    ensure_annotation_dirs,
    extract_frames_from_video,
    list_annotation_samples,
    annotation_stats,
    read_yolo_labels,
    get_sample_image_path,
    get_sample_label_path,
)
from services.dataset_quality import analyze_dataset_quality
from services.annotation_reviews import ReviewConflict, attach_reviews, save_belt_rule, save_review
from services.dataset_convert import get_convert_types, run_convert
from services import admin_jobs, model_versions, customer_limits
from models.training import ModelRevision
from werkzeug.exceptions import Forbidden
import security

training_bp = Blueprint("training", __name__, url_prefix="/api/ai/training")

def _visible_projects():
    from models.project import Project
    from routes.projects import project_for
    from werkzeug.exceptions import Forbidden

    result = set()
    for project in Project.query.all():
        try:
            project_for(project.id)
        except Forbidden:
            continue
        result.add(project.id)
    return result


@training_bp.before_request
def project_guard():
    if request.method != "OPTIONS" and request.view_args:
        return _check_project_access()


@login_required
def _check_project_access():
    from routes.projects import project_for

    args = request.view_args or {}
    if "jid" in args:
        job = TrainingJob.query.get_or_404(args["jid"])
        if request.method not in ("GET", "HEAD") and request.endpoint != "training.test_job":
            access.require_owner(job)
        pid = job.hyperparams_dict().get("projectId")
        if not pid and customer_policy.profile():
            raise Forbidden("训练任务未归属项目")
        if pid:
            project_for(pid)
    if "did" in args:
        dataset = TrainingDataset.query.get_or_404(args["did"])
        if request.method not in ("GET", "HEAD") and request.endpoint != "training.analyze_quality":
            access.require_owner(dataset)
        marker = _dataset_dir(args["did"]) / ".project"
        if customer_policy.profile() and not marker.exists():
            raise Forbidden("数据集未归属项目")
        if marker.exists():
            project_for(int(marker.read_text()))


_IMG_EXT = set(IMG_EXTENSIONS) | {".xml", ".txt", ".yaml", ".yml", ".zip"}
_XML_EXT = {".xml"}

def _upload_root():
    return Path(current_app.config["UPLOAD_FOLDER"])


def _dataset_dir(ds_id):
    return _upload_root() / "datasets" / str(ds_id)


def _run_dir(job):
    return _upload_root() / job.log_dir / (job.run_name or f"train_{job.id}")


def _log_dir(job_id: int):
    return _upload_root() / "training" / "logs" / str(job_id)


def _tail_text(path: Path, offset: int, limit: int):
    if offset < 0:
        offset = 0
    limit = max(256, min(int(limit or 4000), 20000))
    if not path.exists():
        return {"text": "", "nextOffset": offset, "exists": False}
    try:
        with path.open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            offset = min(offset, size)
            stream.seek(offset)
            chunk = stream.read(limit)
    except FileNotFoundError:
        return {"text": "", "nextOffset": offset, "exists": False}
    return {
        "text": chunk.decode("utf-8", errors="replace"),
        "nextOffset": offset + len(chunk),
        "exists": True,
        "size": size,
    }


@training_bp.get("/jobs/<int:jid>/logs")
@permission_required("ai:training:query")
def job_logs(jid):
    """增量读取训练/验证日志。query: type=train|val offset limit"""
    t = (request.args.get("type") or "train").strip().lower()
    offset = int(request.args.get("offset") or 0)
    limit = int(request.args.get("limit") or 4000)
    name = "train.log" if t != "val" else "val.log"
    path = _log_dir(jid) / name
    return jsonify(code=0, data=_tail_text(path, offset, limit))


# ── 数据集 ────────────────────────────────────────────

@training_bp.get("/datasets/formats")
@permission_required("ai:training:query")
def list_dataset_formats():
    """返回支持的数据集格式列表（含详细说明）。"""
    return jsonify(code=0, data=get_format_specs_list())


@training_bp.get("/datasets")
@permission_required("ai:training:list")
def list_datasets():
    page = int(request.args.get("pageNum", 1))
    size = int(request.args.get("pageSize", 10))
    name = request.args.get("name", "").strip()
    q = TrainingDataset.query
    visible = _visible_projects()
    projects = {
        int(marker.parent.name): int(marker.read_text())
        for marker in (_upload_root() / "datasets").glob("*/.project")
        if marker.parent.name.isdigit()
    }
    if customer_policy.profile():
        q = q.filter(TrainingDataset.id.in_(list(projects)))
    hidden = [did for did, pid in projects.items() if pid not in visible]
    if hidden:
        q = q.filter(~TrainingDataset.id.in_(hidden))
    if request.args.get("projectId"):
        pid = request.args.get("projectId", type=int)
        q = q.filter(TrainingDataset.id.in_([did for did, owner in projects.items() if owner == pid]))
    if name:
        q = q.filter(TrainingDataset.name.like(f"%{name}%"))
    total = q.count()
    rows = q.order_by(TrainingDataset.id.desc()).offset((page - 1) * size).limit(size).all()
    linked = {}
    user = security.current_user()
    if rows and all(security.has_perm(user, perm) for perm in ("ai:model:query", "ai:training:query")):
        # Project releases use their own access rules and history.
        ids = [r.id for r in rows if r.id not in projects]
        refs = db.session.query(TrainingJob.dataset_id, ModelRevision.family, ModelRevision.number,
                                TrainingJob.id, TrainingJob.job_name).join(
            ModelRevision, ModelRevision.job_id == TrainingJob.id
        ).filter(TrainingJob.dataset_id.in_(ids)).order_by(TrainingJob.id.desc())
        for did, family, number, jid, name in refs:
            linked.setdefault(did, []).append(dict(family=family, number=number, jobId=jid, name=name))
    return jsonify(code=0, data={"rows": [dict(r.to_dict(), projectId=projects.get(r.id),
                                              revisions=linked.get(r.id, [])) for r in rows], "total": total})


@training_bp.errorhandler(404)
def missing_training_resource(_error):
    # Deleted and inaccessible records must look identical to API clients.
    return jsonify(code=404, message="训练资源不存在或已无访问权限，请刷新列表"), 404


@training_bp.get("/datasets/<int:did>")
@permission_required("ai:training:query")
def get_dataset(did):
    ds = TrainingDataset.query.get_or_404(did)
    return jsonify(code=0, data=ds.to_dict())


@training_bp.post("/datasets")
@permission_required("ai:training:add")
def create_dataset():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify(code=400, message="请输入数据集名称"), 400

    fmt = (data.get("format") or "auto").strip().lower()
    if fmt not in DATASET_FORMATS:
        return jsonify(code=400, message=f"不支持的格式: {fmt}"), 400

    class_names = data.get("classNames") or []
    source_path = (data.get("sourcePath") or "").strip()

    if access.restricted() and (source_path or fmt == "import"):
        return jsonify(code=403, message="非管理员请上传文件，不可引用服务器路径"), 403
    if fmt == "import":
        if not source_path:
            return jsonify(code=400, message="import 格式请填写本地数据集路径 sourcePath"), 400
        src = Path(source_path)
        if not src.exists():
            return jsonify(code=400, message=f"源路径不存在: {source_path}"), 400
        if not is_allowed_import_path(src, Path(current_app.config["BASE_DIR"])):
            return jsonify(code=400, message="仅允许导入项目目录内的数据集路径"), 400
    elif not class_names and fmt not in ("yolo", "auto", "coco", "labelme", "import"):
        return jsonify(code=400, message="请至少填写一个类别名称（YOLO/COCO/LabelMe 可从标注文件推断）"), 400

    project = None
    if customer_policy.profile() and data.get("projectId") is None:
        raise Forbidden("请选择项目")
    if data.get("projectId") is not None:
        from routes.projects import project_for
        project = project_for(data["projectId"], owner=bool(access.bridge_owner()))

    ds = TrainingDataset(
        owner_ref=access.actor(),
        name=name,
        format=fmt,
        source_path=source_path or None,
        split_ratio=float(data.get("splitRatio") or 0.8),
        description=(data.get("description") or "").strip(),
        status="draft",
    )
    ds.set_class_list(class_names)
    db.session.add(ds)
    db.session.flush()

    ds_root = _dataset_dir(ds.id)
    if project and ds.work_org and current_app.config.get("EDGE_V4_PREVIEW"):
        # A fresh primary key can resurrect pre-upgrade labels when SQLite reuses a deleted ID.
        from services import v5_drafts
        if project.org != ds.work_org or ds_root.exists() or ds_root.is_symlink():
            db.session.rollback()
            return jsonify(code=409, message="新草稿位置已有历史文件或项目归属异常，请联系管理员核对"), 409
        v5_drafts.unlink_records(ds, project.id, reused=True)
    raw_dir = ds_root / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    if project:
        (ds_root / ".project").write_text(str(project.id))
    ds.storage_path = str(raw_dir.relative_to(_upload_root())).replace("\\", "/")
    db.session.commit()
    return jsonify(code=0, message="创建成功", data=ds.to_dict())


@training_bp.put("/datasets/<int:did>")
@permission_required("ai:training:edit")
def update_dataset(did):
    ds = TrainingDataset.query.get_or_404(did)
    data = request.get_json(silent=True) or {}
    if access.restricted() and (data.get("sourcePath") or str(data.get("format")).strip().lower() == "import"):
        return jsonify(code=403, message="不可指定服务器路径"), 403
    previous = (ds.class_list(), ds.split_ratio, ds.format, ds.source_path)
    if data.get("name"):
        ds.name = data["name"].strip()
    if "classNames" in data:
        ds.set_class_list(data["classNames"])
    if "splitRatio" in data:
        ds.split_ratio = float(data["splitRatio"])
    if "format" in data:
        fmt = (data.get("format") or "auto").strip().lower()
        if fmt in DATASET_FORMATS:
            ds.format = fmt
    if "sourcePath" in data:
        ds.source_path = (data.get("sourcePath") or "").strip() or None
    if "description" in data:
        ds.description = (data.get("description") or "").strip()
    if previous != (ds.class_list(), ds.split_ratio, ds.format, ds.source_path):
        ds.status = "draft"
    db.session.commit()
    return jsonify(code=0, message="更新成功", data=ds.to_dict())


@training_bp.delete("/datasets/<int:did>")
@permission_required("ai:training:remove")
def delete_dataset(did):
    ds = TrainingDataset.query.get_or_404(did)
    from services import v5_drafts
    from werkzeug.exceptions import Conflict
    from sqlalchemy.exc import SQLAlchemyError
    try:
        cleaned = v5_drafts.remove(ds)
    except ValueError as exc:
        db.session.rollback()
        return jsonify(code=400, message=str(exc)), 400
    except (Conflict, OSError, SQLAlchemyError):
        db.session.rollback()
        return jsonify(code=409, message="草稿删除未完成，请刷新并核对项目与文件状态"), 409
    return jsonify(code=0, message="删除成功" if cleaned else "草稿已移除，隔离文件请联系管理员清理")


@training_bp.post("/datasets/<int:did>/upload")
@permission_required("ai:training:add")
def upload_dataset_files(did):
    """上传数据集文件：图片、XML、YOLO txt、data.yaml 或 zip 压缩包。"""
    ds = TrainingDataset.query.get_or_404(did)
    if ds.format == "import":
        return jsonify(code=400, message="import 格式无需上传，请直接构建"), 400

    raw_dir = _dataset_dir(did) / "raw"

    files = request.files.getlist("files") or request.files.getlist("file")
    if not files:
        f = request.files.get("file")
        files = [f] if f and f.filename else []

    if not files:
        return jsonify(code=400, message="未接收到文件"), 400

    from services import v5_labels
    snapshot = v5_labels.identity(ds)
    try:
        with customer_limits.staging(ds.work_org, raw_dir) as staged:
            ds = v5_labels.fresh(snapshot)
            raw_dir.mkdir(parents=True, exist_ok=True)
            saved, zip_extracted = _save_dataset_files(files, ds, staged, staged != raw_dir)
            with customer_limits.publish(ds.work_org, raw_dir, staged):
                if saved:
                    ds.status = "draft"
                    db.session.commit()
    except customer_limits.LimitError as exc:
        return jsonify(code=400, message=str(exc)), 400
    except (OSError, NotImplementedError, zipfile.BadZipFile):
        return jsonify(code=400, message="上传失败，请检查文件格式、目录和剩余空间"), 400
    detected = detect_dataset_format(raw_dir)
    return jsonify(code=0, message=f"已上传 {saved} 个文件" + (f"，解压 {zip_extracted} 个" if zip_extracted else ""),
                    data={"saved": saved, "zipExtracted": zip_extracted, "detectedFormat": detected})


def _save_dataset_files(files, ds, raw_dir, guarded):
    saved, zip_extracted = 0, 0
    expanded = 0
    for f in files:
        if not f or not f.filename:
            continue
        fname = secure_filename(f.filename)
        ext = Path(fname).suffix.lower()

        if ext == ".zip":
            zip_path = raw_dir / fname
            f.save(str(zip_path))
            saved += 1
            try:
                if guarded:
                    expanded += customer_limits.check_zip(zip_path)
                    if expanded > (current_app.config.get("MAX_CONTENT_LENGTH") or 4 * 1024**3):
                        raise customer_limits.LimitError("压缩包展开后超过单次上传限制")
                zip_extracted += extract_zip_dataset(zip_path, raw_dir)
            except zipfile.BadZipFile:
                raise customer_limits.LimitError(f"无效的 zip 文件: {fname}")
            continue

        if ext not in _IMG_EXT:
            continue

        # 支持 zip 内相对路径（如 images/train/xxx.jpg）
        rel_path = request.form.get("relativePath") or fname
        rel_path = rel_path.replace("\\", "/").lstrip("/")
        if ".." in rel_path:
            continue
        # yolo_flat 在线标注：图片/标签分别放入 images/、labels/
        if ds.format == "yolo_flat" and "/" not in rel_path:
            if ext in IMG_EXTENSIONS:
                rel_path = f"images/{fname}"
            elif ext == ".txt":
                rel_path = f"labels/{fname}"
        target = raw_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        f.save(str(target))
        saved += 1

    return saved, zip_extracted


@training_bp.post("/datasets/<int:did>/build")
@permission_required("ai:training:edit")
def build_dataset(did):
    """多格式数据集 → YOLO 统一格式并生成 data.yaml。"""
    ds = TrainingDataset.query.get_or_404(did)
    if (_dataset_dir(did) / ".review-only").exists():
        return jsonify(code=409, message="仅供复核，不能自动划分或构建。请确认后另建固定划分版本"), 409
    yolo_dir = _dataset_dir(did) / "yolo"
    raw_dir = _dataset_dir(did) / "raw"
    fmt = (ds.format or "auto").lower()
    class_names = ds.class_list()

    source_path = Path(ds.source_path) if ds.source_path else None
    work_dir = raw_dir

    if fmt == "import":
        if not source_path or not source_path.exists():
            return jsonify(code=400, message="import 格式请填写有效的 sourcePath"), 400
        work_dir = source_path
    elif fmt != "import" and not raw_dir.exists():
        return jsonify(code=400, message="请先上传标注数据"), 400

    try:
        train_n, val_n, diag = build_dataset_unified(
            fmt=fmt,
            source_dir=work_dir,
            yolo_dir=yolo_dir,
            class_names=class_names,
            split_ratio=ds.split_ratio or 0.8,
            source_path=source_path,
            app_base_dir=Path(current_app.config["BASE_DIR"]),
        )
    except ValueError as e:
        ds.status = "error"
        db.session.commit()
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        ds.status = "error"
        db.session.commit()
        return jsonify(code=500, message=f"构建失败：{e}"), 500

    if train_n + val_n == 0:
        ds.status = "error"
        db.session.commit()
        found = diag.get("foundClasses") or []
        hint = ""
        if found and class_names and not set(found).intersection(set(class_names)):
            hint = f"；标注类别={found} 与填写类别={class_names} 不匹配（区分大小写）"
        fmt_used = diag.get("format", fmt)
        if fmt_used == "voc" or fmt_used == "voc_standard":
            msg = (
                f"无有效样本（XML {diag.get('xmlTotal', 0)}，跳过 {diag.get('skip', 0)}："
                f"缺图片 {diag.get('skipNoImage', 0)}，无有效框 {diag.get('skipNoBoxes', 0)}，"
                f"解析失败 {diag.get('skipParseError', 0)}）{hint}"
            )
        elif fmt_used in ("coco", "labelme"):
            msg = (
                f"无有效样本（格式={fmt_used}，跳过 {diag.get('skip', 0)}）"
                f"{hint}"
            )
        else:
            msg = f"无有效样本（检测格式={fmt_used}）{hint}"
        return jsonify(code=400, message=msg, data=diag), 400

    # 若构建时从 yaml 推断出类别，回写数据库
    inferred = diag.get("classNames")
    if inferred and not class_names:
        ds.set_class_list(inferred)
        class_names = inferred

    yaml_path = yolo_dir / "data.yaml"
    if not yaml_path.exists():
        yaml_path = write_data_yaml(yolo_dir, class_names)

    ds.train_count = train_n
    ds.val_count = val_n
    ds.yaml_path = str(yaml_path.relative_to(_upload_root())).replace("\\", "/")
    ds.status = "ready"
    db.session.commit()

    fmt_label = DATASET_FORMATS.get(diag.get("format", fmt), diag.get("format", fmt))
    skip = diag.get("skip", 0)
    msg = f"构建完成（{fmt_label}）：训练 {train_n} / 验证 {val_n}"
    if skip:
        msg += f"（跳过 {skip}）"
    return jsonify(code=0, message=msg, data={**ds.to_dict(), "buildInfo": diag})


@training_bp.get("/datasets/<int:did>/samples")
@permission_required("ai:training:query")
def dataset_samples(did):
    """预览数据集文件列表与结构检测。"""
    ds = TrainingDataset.query.get_or_404(did)
    if ds.format == "import" and ds.source_path:
        scan_dir = Path(ds.source_path)
    else:
        scan_dir = _dataset_dir(did) / "raw"
    info = scan_dataset_structure(scan_dir)
    if scan_dir.exists() and ds.format != "import":
        info["annotation"] = annotation_stats(scan_dir)
    return jsonify(code=0, data={"dataset": ds.to_dict(), **info})


# ── 视频抽帧 & 在线标注 ───────────────────────────────

@training_bp.post("/datasets/<int:did>/extract-frames")
@permission_required("ai:training:add")
def extract_dataset_frames(did):
    """上传视频并按间隔抽帧到 raw/images/（用于后续在线标注）。"""
    ds = TrainingDataset.query.get_or_404(did)
    if ds.format == "import":
        return jsonify(code=400, message="import 格式不支持视频抽帧"), 400

    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify(code=400, message="未接收到视频"), 400
    ext = Path(file.filename).suffix.lower()
    allowed = current_app.config.get("VIDEO_ALLOWED_EXT") or {".mp4", ".avi", ".mov", ".mkv"}
    if ext not in allowed:
        return jsonify(code=400, message="不支持的视频格式"), 400

    try:
        frame_interval = int(request.form.get("frameInterval") or 1)
        max_frames = int(request.form.get("maxFrames") or 250)
        start_sec = float(request.form.get("startSec") or 0)
        end_sec_raw = request.form.get("endSec")
        end_sec = float(end_sec_raw) if end_sec_raw not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify(code=400, message="抽帧参数无效"), 400

    raw_dir = _dataset_dir(did) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    ensure_annotation_dirs(raw_dir)

    tmp_name = secure_filename(f"extract_{did}{ext}") or f"extract_{did}{ext}"
    tmp_path = raw_dir / tmp_name
    file.save(str(tmp_path))

    try:
        result = extract_frames_from_video(
            tmp_path,
            raw_dir,
            frame_interval=frame_interval,
            max_frames=max_frames,
            start_sec=start_sec,
            end_sec=end_sec,
        )
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"抽帧失败：{e}"), 500
    finally:
        if tmp_path.is_file():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    if ds.format in ("auto", "voc", "voc_standard", "coco", "labelme"):
        ds.format = "yolo_flat"
    ds.status = "draft"
    db.session.commit()

    stats = annotation_stats(raw_dir)
    return jsonify(
        code=0,
        message=f"抽帧完成，新增 {result['saved']} 张图片",
        data={**result, "annotation": stats, "dataset": ds.to_dict()},
    )


@training_bp.get("/datasets/<int:did>/annotate/samples")
@permission_required("ai:training:query")
def annotate_samples(did):
    """在线标注：样本列表（含已标/未标统计）。"""
    ds = TrainingDataset.query.get_or_404(did)
    if ds.format == "import":
        return jsonify(code=400, message="import 格式请使用外部标注工具"), 400
    raw_dir = _dataset_dir(did) / "raw"
    if not raw_dir.exists():
        return jsonify(code=400, message="数据集目录不存在，请先抽帧或上传图片"), 400
    samples = list_annotation_samples(raw_dir)
    rule = attach_reviews(raw_dir.parent, samples)
    stats = annotation_stats(raw_dir)
    return jsonify(code=0, data={
        "dataset": ds.to_dict(),
        "samples": samples,
        "beltRule": rule,
        "reviewOnly": (raw_dir.parent / ".review-only").exists(),
        "stats": stats,
    })


@training_bp.put("/datasets/<int:did>/annotate/belt-rule")
@permission_required("ai:training:edit")
def update_belt_rule(did):
    ds = TrainingDataset.query.get_or_404(did)
    if ds.status != "draft":
        return jsonify(code=409, message="仅能更新复核草稿"), 409
    try:
        rule = save_belt_rule(_dataset_dir(did), request.get_json(silent=True))
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400
    except ReviewConflict as exc:
        return jsonify(code=409, message=str(exc)), 409
    return jsonify(code=0, data=rule)


@training_bp.put("/datasets/<int:did>/annotate/reviews/<stem>")
@permission_required("ai:training:edit")
def annotate_review(did, stem):
    ds = TrainingDataset.query.get_or_404(did)
    root = _dataset_dir(did)
    if ds.format == "import" or not (root / "raw" / "images").is_dir():
        return jsonify(code=400, message="该数据集不支持在线复核"), 400
    try:
        image = get_sample_image_path(root / "raw", stem)
        review = save_review(root, stem, image, request.get_json(silent=True), reviewer=access.actor())
    except FileNotFoundError:
        return jsonify(code=404, message="图片不存在"), 404
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400
    except ReviewConflict as exc:
        return jsonify(code=409, message=str(exc)), 409
    return jsonify(code=0, data=review)


@training_bp.get("/datasets/<int:did>/annotate/image/<stem>")
@permission_required("ai:training:query")
def annotate_image(did, stem):
    """在线标注：获取样本原图。"""
    ds = TrainingDataset.query.get_or_404(did)
    raw_dir = _dataset_dir(did) / "raw"
    try:
        img_path = get_sample_image_path(raw_dir, stem)
    except FileNotFoundError:
        return jsonify(code=404, message="图片不存在"), 404
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    return send_file(img_path, mimetype=f"image/{img_path.suffix.lstrip('.').lower()}")


@training_bp.get("/datasets/<int:did>/annotate/preview/<stem>")
@permission_required("ai:training:query")
def preview_annotation(did, stem):
    from services.label_quality import sample_preview

    ds = TrainingDataset.query.get_or_404(did)
    raw = _dataset_dir(did) / "raw"
    if ds.format == "import":
        return jsonify(code=400, message="外部目录请先导入项目"), 400
    try:
        image, label = get_sample_image_path(raw, stem), get_sample_label_path(raw, stem)
        if not all(p.resolve().is_relative_to(raw.resolve()) for p in (image, label)):
            raise ValueError("无效样本")
        response = jsonify(code=0, data=sample_preview(image, label, ds.class_list()))
        response.headers["Cache-Control"] = "private, no-store"
        return response
    except (FileNotFoundError, ValueError):
        return jsonify(code=400, message="无法预览此样本，请检查图片和标注文件"), 400


@training_bp.get("/datasets/<int:did>/annotate/labels/<stem>")
@permission_required("ai:training:query")
def annotate_labels_get(did, stem):
    """在线标注：读取 YOLO 标签。"""
    ds = TrainingDataset.query.get_or_404(did)
    raw_dir = _dataset_dir(did) / "raw"
    from services import v5_labels
    from werkzeug.exceptions import Conflict
    try:
        with v5_labels.lock(raw_dir):
            image, lbl_path = v5_labels.paths(raw_dir, stem)
            class_names = ds.class_list()
            boxes = read_yolo_labels(lbl_path, class_names)
            revision = v5_labels.revision(image, lbl_path, class_names)
    except FileNotFoundError:
        return jsonify(code=404, message="图片不存在"), 404
    except (ValueError, Conflict):
        return jsonify(code=409, message="样本已发生变化，请刷新"), 409
    return jsonify(code=0, data={"stem": stem, "boxes": boxes, "classNames": class_names,
                                 "revision": revision})


def _edit_annotation(did, stem, *, delete=False):
    from services import v5_labels
    from werkzeug.exceptions import Conflict
    from sqlalchemy.exc import SQLAlchemyError
    ds = TrainingDataset.query.get_or_404(did)
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(code=400, message="标签格式错误"), 400
    try:
        result = v5_labels.edit_original(ds, stem, data, delete=delete)
    except FileNotFoundError:
        return jsonify(code=404, message="图片不存在"), 404
    except Conflict as exc:
        return jsonify(code=409, message=exc.description), 409
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400
    except (SQLAlchemyError, OSError):
        return jsonify(code=409, message="保存失败，请刷新样本再试"), 409
    message = "标签已清除" if delete else f"已保存 {result['boxCount']} 个标注框"
    return jsonify(code=0, message=message, data=result)


@training_bp.put("/datasets/<int:did>/annotate/labels/<stem>")
@permission_required("ai:training:edit")
def annotate_labels_put(did, stem):
    return _edit_annotation(did, stem)


@training_bp.delete("/datasets/<int:did>/annotate/labels/<stem>")
@permission_required("ai:training:edit")
def annotate_labels_delete(did, stem):
    return _edit_annotation(did, stem, delete=True)


# ── 四套独立标注工具（Web / X-AnyLabeling / CVAT / Roboflow）──

@training_bp.get("/datasets/<int:did>/annotate/tools")
@permission_required("ai:training:query")
def annotate_tools_list(did):
    """列出四套标注工具状态（互不影响的独立工作区）。"""
    from services.annotate_tools import list_tools

    ds = TrainingDataset.query.get_or_404(did)
    if ds.format == "import":
        return jsonify(code=400, message="import 格式请使用外部目录，不走平台工具工作区"), 400
    tools = list_tools(_dataset_dir(did))
    return jsonify(code=0, data={"dataset": ds.to_dict(), "tools": tools})


@training_bp.post("/datasets/<int:did>/annotate/tools/<tool>/export")
@permission_required("ai:training:add")
def annotate_tool_export(did, tool):
    """X-AnyLabeling：导出独立标注包 zip。"""
    from services.annotate_tools import TOOL_XANY, export_xanylabeling_pack

    if tool != TOOL_XANY:
        return jsonify(code=400, message="当前仅 X-AnyLabeling 支持导出标注包"), 400
    ds = TrainingDataset.query.get_or_404(did)
    try:
        pack = export_xanylabeling_pack(_dataset_dir(did), ds.class_list())
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    return send_file(pack, as_attachment=True, download_name=pack.name)


@training_bp.post("/datasets/<int:did>/annotate/tools/<tool>/import")
@permission_required("ai:training:edit")
def annotate_tool_import(did, tool):
    """向指定工具工作区导入 YOLO 标签（zip 或多个 .txt），不自动覆盖 raw。"""
    from services.annotate_tools import ALL_TOOLS, TOOL_WEB, import_yolo_label_files, import_yolo_labels_zip

    if tool not in ALL_TOOLS or tool == TOOL_WEB:
        return jsonify(code=400, message="请指定 xanylabeling / cvat / roboflow"), 400
    ds = TrainingDataset.query.get_or_404(did)
    dataset_dir = _dataset_dir(did)
    try:
        if "file" in request.files:
            f = request.files["file"]
            raw = f.read()
            name = (f.filename or "").lower()
            if name.endswith(".zip"):
                result = import_yolo_labels_zip(dataset_dir, tool, raw)
            elif name.endswith(".txt"):
                result = import_yolo_label_files(dataset_dir, tool, [(f.filename, raw)])
            else:
                return jsonify(code=400, message="请上传 .zip 或 .txt"), 400
        elif request.files:
            pairs = []
            for key in request.files:
                for f in request.files.getlist(key):
                    pairs.append((f.filename or "label.txt", f.read()))
            result = import_yolo_label_files(dataset_dir, tool, pairs)
        else:
            return jsonify(code=400, message="未接收到文件"), 400
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except zipfile.BadZipFile:
        return jsonify(code=400, message="无效的 zip 文件"), 400
    return jsonify(code=0, message="已导入到工具独立工作区", data=result)


@training_bp.post("/datasets/<int:did>/annotate/tools/<tool>/apply")
@permission_required("ai:training:edit")
def annotate_tool_apply(did, tool):
    """将工具工作区标签回灌到 raw/labels（供构建训练）。"""
    from services.annotate_tools import ALL_TOOLS, apply_tool_labels

    if tool not in ALL_TOOLS:
        return jsonify(code=400, message="未知工具"), 400
    ds = TrainingDataset.query.get_or_404(did)
    mode = (request.json or {}).get("mode") if request.is_json else request.form.get("mode")
    mode = (mode or "merge").strip().lower()
    if mode not in ("merge", "replace"):
        return jsonify(code=400, message="mode 须为 merge 或 replace"), 400
    try:
        result = apply_tool_labels(_dataset_dir(did), tool, mode=mode)
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    ds.status = "draft"
    db.session.commit()
    return jsonify(code=0, message="已回灌到 raw/labels", data=result)


@training_bp.post("/datasets/<int:did>/annotate/tools/cvat/push")
@permission_required("ai:training:add")
def annotate_cvat_push(did):
    from services.annotate_tools import cvat_push, _mask_secrets

    ds = TrainingDataset.query.get_or_404(did)
    try:
        result = cvat_push(_dataset_dir(did), ds.name, ds.class_list(), dataset_id=did)
    except ValueError as e:
        return jsonify(code=400, message=_mask_secrets(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"CVAT 推送失败：{_mask_secrets(e)}"), 500
    return jsonify(code=0, message="已推送到 CVAT", data=result)


@training_bp.post("/datasets/<int:did>/annotate/tools/cvat/pull")
@permission_required("ai:training:edit")
def annotate_cvat_pull(did):
    from services.annotate_tools import cvat_pull, _mask_secrets

    ds = TrainingDataset.query.get_or_404(did)
    try:
        result = cvat_pull(_dataset_dir(did))
    except ValueError as e:
        return jsonify(code=400, message=_mask_secrets(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"CVAT 拉取失败：{_mask_secrets(e)}"), 500
    return jsonify(code=0, message="已拉取到 CVAT 独立工作区", data=result)


@training_bp.post("/datasets/<int:did>/annotate/tools/roboflow/push")
@permission_required("ai:training:add")
def annotate_roboflow_push(did):
    from services.annotate_tools import roboflow_push, _mask_secrets

    ds = TrainingDataset.query.get_or_404(did)
    try:
        result = roboflow_push(_dataset_dir(did), ds.name, ds.class_list(), dataset_id=did)
    except ValueError as e:
        return jsonify(code=400, message=_mask_secrets(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"Roboflow 推送失败：{_mask_secrets(e)}"), 500
    return jsonify(code=0, message="已推送到 Roboflow", data=result)


@training_bp.post("/datasets/<int:did>/annotate/tools/roboflow/pull")
@permission_required("ai:training:edit")
def annotate_roboflow_pull(did):
    from services.annotate_tools import roboflow_pull, _mask_secrets

    ds = TrainingDataset.query.get_or_404(did)
    data = request.get_json(silent=True) or {}
    version = data.get("version")
    try:
        ver = int(version) if version is not None and str(version).strip() != "" else None
    except (TypeError, ValueError):
        return jsonify(code=400, message="version 须为整数"), 400
    try:
        result = roboflow_pull(_dataset_dir(did), version=ver)
    except ValueError as e:
        return jsonify(code=400, message=_mask_secrets(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"Roboflow 拉取失败：{_mask_secrets(e)}"), 500
    return jsonify(code=0, message="已拉取到 Roboflow 独立工作区", data=result)


# ── 标注质量检测 & 格式转换 ───────────────────────────

@training_bp.post("/datasets/<int:did>/quality/analyze")
@permission_required("ai:training:query")
def analyze_quality(did):
    """分析数据集标注质量（YOLO 配对、类别分布、框统计等）。"""
    ds = TrainingDataset.query.get_or_404(did)
    data = request.get_json(silent=True) or {}
    mode = (data.get("mode") or "raw").strip().lower()
    class_names = ds.class_list()

    if mode == "yaml":
        if not ds.yaml_path:
            return jsonify(code=400, message="数据集尚未构建，无法使用 YAML 模式分析"), 400
        yaml_path = _upload_root() / ds.yaml_path
        yolo_dir = yaml_path.parent
        try:
            report = analyze_dataset_quality(yolo_dir, class_names=class_names, yaml_path=yaml_path)
        except ValueError as e:
            return jsonify(code=400, message=str(e)), 400
    else:
        if ds.format == "import" and ds.source_path:
            source_dir = Path(ds.source_path)
        else:
            source_dir = _dataset_dir(did) / "raw"
        if not source_dir.exists():
            return jsonify(code=400, message="数据集目录不存在，请先上传或抽帧"), 400
        try:
            report = analyze_dataset_quality(source_dir, class_names=class_names)
        except ValueError as e:
            return jsonify(code=400, message=str(e)), 400

    return jsonify(code=0, message="分析完成", data={
        "dataset": ds.to_dict(),
        "mode": mode,
        "report": report,
        "analyzedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })


@training_bp.get("/datasets/convert/types")
@permission_required("ai:training:query")
def list_convert_types():
    return jsonify(code=0, data=get_convert_types())


@training_bp.post("/datasets/<int:did>/convert")
@permission_required("ai:training:edit")
def convert_dataset(did):
    """数据集格式转换。"""
    ds = TrainingDataset.query.get_or_404(did)
    data = request.get_json(silent=True) or {}
    convert_type = (data.get("type") or "").strip()
    if not convert_type:
        return jsonify(code=400, message="请选择转换类型"), 400

    class_names = ds.class_list()
    if data.get("classNames"):
        class_names = data["classNames"]
    class_map = data.get("classMap") or []

    ds_root = _dataset_dir(did)
    if ds.format == "import" and ds.source_path:
        source_dir = Path(ds.source_path)
    else:
        source_dir = ds_root / "raw"

    if access.restricted() and (data.get("targetSubdir") or data.get("exportSubdir")):
        return jsonify(code=403, message="请使用数据集默认转换目录"), 403
    target_sub = (data.get("targetSubdir") or "").strip().strip("/\\")
    if target_sub:
        target_dir = ds_root / target_sub
    else:
        target_dir = source_dir

    export_sub = (data.get("exportSubdir") or "").strip()
    export_dir = None
    if export_sub:
        export_dir = ds_root / export_sub

    if not source_dir.exists():
        return jsonify(code=400, message="源数据目录不存在"), 400

    try:
        result = run_convert(
            convert_type,
            source_dir,
            target_dir,
            class_names=class_names,
            class_map=class_map,
            export_dir=export_dir,
        )
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"转换失败：{e}"), 500

    if convert_type in ("labelme_to_yolo", "voc_to_yolo") and ds.format in ("auto", "voc", "labelme"):
        ds.format = "yolo_flat"
    if convert_type in ("labelme_to_yolo", "voc_to_yolo") and result.get("classNames") and not ds.class_list():
        ds.set_class_list(result["classNames"])
    ds.status = "draft"
    db.session.commit()

    stats = annotation_stats(target_dir if (target_dir / "images").exists() else source_dir)
    return jsonify(code=0, message="转换完成", data={
        "dataset": ds.to_dict(),
        "result": result,
        "annotation": stats,
    })


# ── 训练任务 ──────────────────────────────────────────

@training_bp.get("/base-models")
@permission_required("ai:training:query")
def get_base_models():
    """训练基座模型列表（含 YOLO11 / 本地羽毛球微调权重）。"""
    opts = list_base_models(Path(current_app.config["UPLOAD_FOLDER"]))
    if security.has_perm(security.current_user(), "ai:model:query"):
        opts.extend(model_versions.detection_bases())
    return jsonify(code=0, data=opts)


@training_bp.get("/presets/badminton")
@permission_required("ai:training:query")
def badminton_training_preset():
    """羽毛球检测自训预设：数据集默认值 + 推荐基座 + 部署字段。"""
    return jsonify(code=0, data={
        "dataset": {
            "name": "羽毛球检测-Roboflow",
            "format": "auto",
            "classNames": ["badminton"],
            "splitRatio": 0.8,
            "hint": "Roboflow 导出 YOLO11/YOLOv8 zip 上传到 raw；可用「抽帧」叠加自有比赛视频后标注微调",
        },
        "job": {
            "jobName": "羽毛球YOLO11n自训",
            "baseModel": "yolo11n.pt",
            "epochs": 80,
            "batch": 8,
            "imgsz": 960,
            "device": "cpu",
            "patience": 25,
        },
        "finetuneBase": "local:yolo11s-ball",
        "deploy": badminton_deploy_defaults(type("J", (), {"id": 0, "base_model": "yolo11n.pt"})()),
        "workflow": [
            "Roboflow Universe 选羽毛球/shuttlecock 数据集 → Export → YOLO11 或 YOLOv8 zip",
            "训练页新建数据集（格式自动检测）→ 上传 zip → 构建",
            "可选：抽帧自有比赛视频 → 标注 → 再构建（微调场景更准）",
            "新建训练任务：基座 YOLO11n/s 或 local:yolo11s-ball → 启动训练",
            "完成后「部署到羽毛球分析」→ 羽毛球分析页自动优先选用",
        ],
    })


@training_bp.get("/jobs")
@permission_required("ai:training:list")
def list_jobs():
    page = int(request.args.get("pageNum", 1))
    size = int(request.args.get("pageSize", 10))
    status = request.args.get("status", "").strip()
    q = TrainingJob.query
    visible = _visible_projects()
    candidates = TrainingJob.query.filter(TrainingJob.hyperparams.contains('"projectId"')).all()
    if customer_policy.profile():
        q = q.filter(TrainingJob.id.in_([j.id for j in candidates]))
    hidden = [j.id for j in candidates if j.hyperparams_dict().get("projectId") not in visible]
    if hidden:
        q = q.filter(~TrainingJob.id.in_(hidden))
    if request.args.get("projectId"):
        pid = request.args.get("projectId", type=int)
        q = q.filter(TrainingJob.id.in_([
            job.id for job in candidates if pid in visible and job.hyperparams_dict().get("projectId") == pid
        ]))
    if status:
        q = q.filter(TrainingJob.status == status)
    total = q.count()
    rows = q.order_by(TrainingJob.id.desc()).offset((page - 1) * size).limit(size).all()
    refs = db.session.query(ModelRevision.job_id, ModelRevision.family, ModelRevision.number).filter(
        ModelRevision.job_id.in_([r.id for r in rows]))
    revisions = {jid: dict(family=f, number=n) for jid, f, n in refs}
    return jsonify(code=0, data={"rows": [dict(r.to_dict(), revision=revisions.get(r.id)) for r in rows], "total": total})


@training_bp.get("/jobs/<int:jid>")
@permission_required("ai:training:query")
def get_job(jid):
    job = TrainingJob.query.get_or_404(jid)
    return jsonify(code=0, data=job.to_dict(detail=True))


@training_bp.get("/jobs/<int:jid>/progress")
@permission_required("ai:training:query")
def job_progress(jid):
    job = TrainingJob.query.get_or_404(jid)
    task = None
    if job.worker_job_id and job.status in ("pending", "running", "cancelling"):
        task = admin_jobs.state(job.worker_job_id)
        if task and task["status"] == "error":
            job.status = "failed"
            job.error_message = task.get("error") or "训练 worker 已停止"
            db.session.commit()
    data = job.to_dict(detail=True)
    data["queued"] = bool(job.status == "pending" and task and task["status"] in ("queued", "running"))
    # 补充训练曲线图资源路径
    charts = {}
    if job.log_dir:
        log_abs = _run_dir(job)
        for name in ("results.png", "confusion_matrix.png", "F1_curve.png", "PR_curve.png",
                     "BoxF1_curve.png", "BoxPR_curve.png"):
            p = log_abs / name
            if p.exists():
                charts[name] = f"/api/ai/training/jobs/{jid}/artifact/{name}"
    data["charts"] = charts
    return jsonify(code=0, data=data)


@training_bp.get("/jobs/<int:jid>/artifact/<path:filename>")
@permission_required("ai:training:query")
def job_artifact(jid, filename):
    job = TrainingJob.query.get_or_404(jid)
    if not job.log_dir:
        return jsonify(code=404, message="产物不存在"), 404
    log_abs = _run_dir(job)
    path = (log_abs / filename).resolve()
    if not path.is_relative_to(log_abs.resolve()):
        return jsonify(code=403, message="非法路径"), 403
    if not path.exists():
        return jsonify(code=404, message="文件不存在"), 404
    return send_file(path)


@training_bp.post("/jobs")
@permission_required("ai:training:add")
def create_job():
    data = request.get_json(silent=True) or {}
    name = (data.get("jobName") or "").strip()
    dataset_id = data.get("datasetId")
    if not name:
        return jsonify(code=400, message="请输入任务名称"), 400
    if not dataset_id:
        return jsonify(code=400, message="请选择数据集"), 400
    ds = TrainingDataset.query.get(dataset_id)
    if (_dataset_dir(int(dataset_id)) / ".project").exists():
        return jsonify(code=400, message="项目草稿须先发布版本，再到项目中心建任务"), 400
    if not ds or ds.status != "ready":
        return jsonify(code=400, message="数据集未就绪，请先构建"), 400

    if "revisionFamily" in data:
        from models import AiModel
        if type(data["revisionFamily"]) is not int:
            return jsonify(code=400, message="模型系列编号无效"), 400
        access.require_owner(AiModel.query.get_or_404(data["revisionFamily"]))
        if not all(security.has_perm(security.current_user(), perm) for perm in ("ai:model:query", "ai:training:query")):
            return jsonify(code=403, message="没有模型版本访问权限"), 403

    base = data.get("baseModel") or "yolo11n.pt"
    if not isinstance(base, str):
        return jsonify(code=400, message="基座标识无效"), 400
    if base.startswith("kyeeai:") and not all(
            security.has_perm(security.current_user(), perm) for perm in ("ai:model:query", "ai:training:query")):
        return jsonify(code=403, message="没有模型或训练查询权限"), 403
    hp = normalize_train_hyperparams(data)
    job = TrainingJob(
        owner_ref=access.actor(),
        job_name=name,
        dataset_id=dataset_id,
        base_model=base,
        framework="ultralytics",
        status="pending",
        total_epochs=hp["epochs"],
    )
    job.set_hyperparams(hp)
    db.session.add(job)
    db.session.flush()
    job.run_name = f"train_{job.id}"
    try:
        model_versions.standalone_head(job, data)
        if "revisionFamily" in data:
            model_versions.add_candidate(job, data, authorize=access.require_owner)
    except (ValueError, OSError) as exc:
        db.session.rollback()
        return jsonify(code=400, message=str(exc)), 400
    db.session.commit()
    return jsonify(code=0, message="创建成功", data=job.to_dict())


@training_bp.post("/jobs/<int:jid>/resume")
@permission_required("ai:training:edit")
def resume_job(jid):
    job = TrainingJob.query.filter_by(id=jid).with_for_update().first_or_404()
    try:
        customer_limits.check_training(job)
    except customer_limits.LimitError as exc:
        return jsonify(code=409, message=str(exc)), 409
    if job.status not in ("cancelled", "failed"):
        return jsonify(code=400, message="仅已取消或失败的任务可续训"), 400
    active = admin_jobs.state(job.worker_job_id) if job.worker_job_id else None
    if active and active["status"] in ("queued", "running"):
        return jsonify(code=409, message="原训练进程尚未退出，请稍后再试"), 409
    try:
        model_versions.check_inputs(job)
        dataset, _ = job_inputs(job)
    except (ValueError, OSError) as exc:
        return jsonify(code=400, message=str(exc)), 400
    if not dataset or dataset.status != "ready" or not dataset.yaml_path:
        return jsonify(code=400, message="原数据集未就绪"), 400
    try:
        checkpoint, epoch = resume_checkpoint(job, _upload_root())
    except (ValueError, OSError) as exc:
        return jsonify(code=400, message=str(exc)), 400
    yaml_path = _upload_root() / dataset.yaml_path
    if not yaml_path.is_file() or yaml_path.stat().st_mtime_ns > checkpoint.stat().st_mtime_ns:
        return jsonify(code=400, message="原数据集已重新构建或不存在，不能直接续训"), 400
    data = request.get_json(silent=True) or {}
    hp = job.hyperparams_dict()
    hp["workers"] = (0 if job.framework == HEAD_TRAINING else
                     training_workers(data.get("workers", 8), hp.get("device", "cpu")))
    hp["resumeEpoch"] = epoch
    job.set_hyperparams(hp)
    job.current_epoch = epoch
    job.progress = min(99, int(epoch * 100 / job.total_epochs))
    job.status = "pending"
    job.error_message = None
    clear_cancel(jid, _upload_root())
    job.worker_job_id = admin_jobs.enqueue("admin:training-run", args=[jid])
    db.session.commit()
    return jsonify(code=0, message=f"已提交续训，从第 {epoch + 1} 轮继续", data=job.to_dict(detail=True))


@training_bp.post("/jobs/<int:jid>/start")
@permission_required("ai:training:edit")
def start_job(jid):
    job = TrainingJob.query.filter_by(id=jid).with_for_update().first_or_404()
    try:
        customer_limits.check_training(job)
    except customer_limits.LimitError as exc:
        return jsonify(code=409, message=str(exc)), 409
    active = admin_jobs.state(job.worker_job_id) if job.worker_job_id else None
    if active and active["status"] in ("queued", "running"):
        return jsonify(code=400, message="任务已在队列或正在训练中"), 400
    if job.status == "running":
        return jsonify(code=400, message="任务正在训练中"), 400
    if job.status == "done":
        return jsonify(code=400, message="任务已完成，请新建任务"), 400
    try:
        model_versions.check_inputs(job)
        dataset, _ = job_inputs(job)
    except (ValueError, OSError) as exc:
        return jsonify(code=400, message=str(exc)), 400
    if not dataset or dataset.status != "ready" or not dataset.yaml_path:
        return jsonify(code=400, message="数据集已修改或未就绪，请先重新构建"), 400
    if job.current_epoch or job.hyperparams_dict().get("resumeEpoch"):
        return jsonify(code=400, message="已有训练进度，请使用断点续训，避免覆盖原权重"), 400
    if job.status not in ("pending", "failed", "cancelled"):
        return jsonify(code=400, message="任务暂时不能启动"), 400

    job.status = "pending"
    job.error_message = None
    job.progress = 0
    job.current_epoch = 0
    clear_cancel(jid, Path(current_app.config["UPLOAD_FOLDER"]))
    db.session.commit()

    job.worker_job_id = admin_jobs.enqueue("admin:training-run", args=[jid])
    db.session.commit()
    return jsonify(code=0, message="训练已启动", data=job.to_dict())


@training_bp.post("/jobs/<int:jid>/cancel")
@permission_required("ai:training:edit")
def cancel_job(jid):
    """取消训练：落盘取消标志 + 状态 cancelling/cancelled，训练线程在 batch 回调中停止。

    body/query ``force=true``：立即标记为已取消（用于后端重启后训练线程已死亡的情况）。
    """
    job = TrainingJob.query.get_or_404(jid)
    upload_root = Path(current_app.config["UPLOAD_FOLDER"])
    data = request.get_json(silent=True) or {}
    force = bool(data.get("force") or request.args.get("force") in ("1", "true", "yes"))

    if job.status == "cancelled":
        clear_cancel(jid, upload_root)
        return jsonify(code=0, message="任务已取消", data=job.to_dict())

    if force and job.status in ("running", "cancelling", "pending"):
        request_cancel(jid, upload_root)
        if job.worker_job_id:
            from services.job_store import cancel_queued_job
            cancel_queued_job(job.worker_job_id, "用户强制取消训练")
        job.status = "cancelled"
        job.error_message = "用户强制取消训练"
        db.session.commit()
        return jsonify(code=0, message="已强制标记为取消", data=job.to_dict())

    if job.status == "cancelling":
        request_cancel(jid, upload_root)
        return jsonify(code=0, message="正在取消中，请稍候（当前 batch 结束后停止）", data=job.to_dict())

    if job.status == "pending":
        request_cancel(jid, upload_root)
        if job.worker_job_id:
            from services.job_store import cancel_queued_job
            cancel_queued_job(job.worker_job_id, "用户取消训练")
        job.status = "cancelled"
        job.error_message = "用户取消训练"
        db.session.commit()
        return jsonify(code=0, message="已取消待启动任务", data=job.to_dict())

    if job.status != "running":
        return jsonify(code=400, message="仅待训练/训练中的任务可取消"), 400

    request_cancel(jid, upload_root)
    job.status = "cancelling"
    job.error_message = "正在取消，将在当前 batch 结束后停止…"
    db.session.commit()
    return jsonify(
        code=0,
        message="已请求取消：训练将在当前 batch 结束后停止（首轮较慢时请稍候）",
        data=job.to_dict(),
    )


@training_bp.delete("/jobs/<int:jid>")
@permission_required("ai:training:remove")
def delete_job(jid):
    job = TrainingJob.query.get_or_404(jid)
    if ModelRevision.query.filter_by(job_id=jid).first():
        return jsonify(code=409, message="该任务已纳入模型版本历史，不能删除"), 409
    if job.status in ("running", "cancelling"):
        return jsonify(code=400, message="请先取消运行中的任务"), 400
    validation = admin_jobs.state(job.validation_job_id) if job.validation_job_id else None
    if validation and validation["status"] == "running":
        return jsonify(code=400, message="验证进行中，请稍后删除"), 400
    from services.job_store import cancel_queued_job
    if job.worker_job_id:
        cancel_queued_job(job.worker_job_id, "训练任务已删除")
    if job.validation_job_id:
        cancel_queued_job(job.validation_job_id, "训练任务已删除")
    root = _upload_root() / "training" / "runs" / str(jid)
    wroot = _upload_root() / "training" / "weights" / str(jid)
    for p in (root, wroot):
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
    db.session.delete(job)
    db.session.commit()
    return jsonify(code=0, message="删除成功")


# ── 验证 / 测试 / 导出 / 部署 ─────────────────────────

@training_bp.post("/jobs/<int:jid>/validate")
@permission_required("ai:training:query")
def validate_job(jid):
    """启动后台验证任务（写 val.log），并用 validate-progress 查询结果。"""
    job = TrainingJob.query.get_or_404(jid)
    if not job.output_weight_path:
        return jsonify(code=400, message="任务尚无训练权重"), 400

    active = admin_jobs.state(job.validation_job_id) if job.validation_job_id else None
    if active and active["status"] in ("queued", "running"):
        return jsonify(code=400, message="验证正在进行中"), 400
    job.validation_job_id = admin_jobs.enqueue("admin:training-validate", args=[jid])
    db.session.commit()
    return jsonify(code=0, message="验证已启动")


@training_bp.get("/jobs/<int:jid>/validate-progress")
@permission_required("ai:training:query")
def validate_progress(jid):
    job = TrainingJob.query.get_or_404(jid)
    state = admin_jobs.state(job.validation_job_id) if job.validation_job_id else None
    if state is None:
        return jsonify(code=0, data={"status": "idle", "progress": 0})
    return jsonify(code=0, data={
        "status": state["status"], "progress": 100 if state["status"] in ("done", "error") else 10,
        "result": state.get("result"), "error": state.get("error"),
    })


@training_bp.get("/jobs/<int:jid>/image-settings")
@permission_required("ai:training:query")
def job_image_settings(jid):
    return image_detection.settings_response(TrainingJob.query.get_or_404(jid))


@training_bp.put("/jobs/<int:jid>/image-settings")
@permission_required("ai:training:edit")
def save_job_image_settings(jid):
    return image_detection.settings_response(TrainingJob.query.get_or_404(jid), update=True)


@training_bp.post("/jobs/<int:jid>/test")
@permission_required("ai:training:query")
def test_job(jid):
    job = TrainingJob.query.get_or_404(jid)
    if not job.output_weight_path:
        return jsonify(code=400, message="任务尚无训练权重"), 400
    file = request.files.get("image")
    if not file or not file.filename:
        return jsonify(code=400, message="请上传测试图片"), 400
    weight_abs = _upload_root() / job.output_weight_path
    try:
        rev = ModelRevision.query.filter_by(job_id=jid, model_id=None).first()
        if rev:
            weight_abs = model_versions.candidate_path(rev)
        options = image_detection.for_request(_upload_root(), job, request.form)
        if options["mode"] in ("smart", "fixed") and weight_abs.suffix.lower() != ".onnx":
            data = image_detection.smart_predict(weight_abs, file.read(), options)
        else:
            data = test_predict(weight_abs, file.read(), conf=options["confidence"])
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"测试失败：{e}"), 500
    return jsonify(code=0, message="测试完成", data=data)


@training_bp.post("/jobs/<int:jid>/export")
@permission_required("ai:training:edit")
def export_job(jid):
    job = TrainingJob.query.get_or_404(jid)
    if not job.output_weight_path:
        return jsonify(code=400, message="任务尚无训练权重"), 400
    data = request.get_json(silent=True) or {}
    fmt = (data.get("format") or "onnx").lower()
    weight_abs = _upload_root() / job.output_weight_path
    out_dir = _upload_root() / "training" / "exports" / str(jid)
    try:
        dest = export_model(weight_abs, out_dir, fmt=fmt)
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"导出失败：{e}"), 500
    rel = str(dest.relative_to(_upload_root())).replace("\\", "/")
    return jsonify(code=0, message="导出成功", data={
        "path": rel,
        "fileName": dest.name,
        "size": dest.stat().st_size,
        "downloadUrl": f"/api/ai/training/jobs/{jid}/download-export?file={dest.name}",
    })


@training_bp.get("/jobs/<int:jid>/download-export")
@permission_required("ai:training:query")
def download_export(jid):
    job = TrainingJob.query.get_or_404(jid)
    fname = request.args.get("file", "")
    if not fname:
        return jsonify(code=400, message="缺少 file 参数"), 400
    path = (_upload_root() / "training" / "exports" / str(jid) / secure_filename(fname)).resolve()
    export_root = (_upload_root() / "training" / "exports" / str(jid)).resolve()
    if not path.is_relative_to(export_root) or not path.exists():
        return jsonify(code=404, message="文件不存在"), 404
    return send_file(path, as_attachment=True)


@training_bp.post("/jobs/<int:jid>/deploy")
@permission_required("ai:training:edit")
def deploy_job(jid):
    """将 best.pt 注册到模型管理（ai_model）。

    body 可选 forBadminton=true：自动填写羽毛球分析可用的 category/task/modelKey。
    """
    job = TrainingJob.query.filter_by(id=jid).with_for_update().first_or_404()
    if job.status != "done":
        return jsonify(code=400, message="仅已完成的训练任务可部署"), 400
    data = request.get_json(silent=True) or {}
    for_badminton = bool(data.get("forBadminton") or data.get("preset") == "badminton")
    defaults = badminton_deploy_defaults(job) if for_badminton else {}
    model_name = (data.get("modelName") or defaults.get("modelName") or job.job_name).strip()
    model_key = (data.get("modelKey") or defaults.get("modelKey") or f"custom-{jid}").strip()
    category = (data.get("category") or defaults.get("category") or "目标检测").strip()
    description = (data.get("description") or defaults.get("description") or "").strip()
    task = (data.get("task") or defaults.get("task") or "object-detection").strip()
    library = (data.get("library") or defaults.get("library") or "ultralytics").strip()
    version = (data.get("version") or defaults.get("version") or "v11").strip()
    if not model_name or not model_key:
        return jsonify(code=400, message="请填写模型名称与标识"), 400
    try:
        m = deploy_to_ai_model(
            current_app._get_current_object(), job,
            model_name, model_key, category, description,
            task=task, library=library, version=version,
        )
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"部署失败：{e}"), 500
    return jsonify(code=0, message="已部署到模型管理", data={
        "modelId": m.id,
        "modelKey": m.model_key,
        "forBadminton": for_badminton,
    })
