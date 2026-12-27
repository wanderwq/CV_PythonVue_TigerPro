"""Content-verified project assets. Paths and manifests never come from the client."""

import hashlib
import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import yaml
from flask import current_app
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import Activity, Grant, Project, Release
from services.training import IMG_EXTENSIONS

RIGHTS = {"use", "copy", "download", "delegate"}


def storage():
    if current_app.config.get("EDGE_V4_PREVIEW"):
        if current_app.testing:
            return Path(current_app.config["UPLOAD_FOLDER"]) / ".test-releases"
        return Path(current_app.instance_path) / "releases"
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve().parent / ".ai-releases"


def sha(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


from contextvars import ContextVar
worker_actor=ContextVar("worker_actor",default=None)


def accessible(grant):
    if current_app.config.get("EDGE_V4_PREVIEW") and grant:
        from models.project import ResourceDelivery
        record = ResourceDelivery.query.filter_by(grant_id=grant.id).first()
        if record:
            from services.resource_hub import in_audience
            if not in_audience(record):
                return False
            from flask import has_request_context
            from security import has_perm, current_user
            if has_request_context() and not has_perm(current_user(), "ai:resource:list"):
                return False
            project = db.session.get(Project, grant.target)
            if not project or record.revoked or record.customer != project.org or record.target != project.id:
                return False
    visited = set()
    while grant:
        if grant.id in visited or grant.revoked or grant.expires <= datetime.utcnow():
            return False
        visited.add(grant.id)
        if not grant.parent:
            return True
        grant = db.session.get(Grant, grant.parent)
    return False


def rights(project, asset):
    if asset.project == project:
        return RIGHTS
    return {
        r
        for g in Grant.query.filter_by(asset=asset.id, target=project).all()
        if accessible(g)
        for r in g.rights
    }


def require(project, aid, action="use", kind=None):
    a = db.session.get(Release, int(aid))
    allowed = rights(project, a) if a else set()
    if action == "train" and "view" not in allowed:
        action = "copy" if kind == "model" else "use"
    if not a or (kind and a.kind != kind) or action not in allowed:
        raise Forbidden("未获得指定版本的操作权限，或授权已失效")
    return a


def root(a):
    return storage() / a.folder


def public_model(a):
    """Resolve a *granted* catalog release. Workers cannot see platform assets via ORM."""
    from flask import has_request_context
    from models.ai_model import AiModel
    from werkzeug.exceptions import Forbidden
    public_id = a.info.get("publicId")
    if not public_id or a.project != 0 or a.source != public_id:
        raise Forbidden("公共模型版本无效")
    if has_request_context():
        model = AiModel.query.filter(AiModel.in_catalog, AiModel.id == public_id).first()
    else:
        # Never widen worker_scope. Select only the one active, platform-owned
        # catalog entry, after the caller's project grant check.
        col = AiModel.__table__.c
        model = db.session.execute(db.select(col.public_base, col.file_path, col.status, col.model_key, col.task)
            .where(col.id == public_id, col.work_org.is_(None), col.public_base.is_(True),
                   col.status == "0")).first()
    if not model or model.model_key != a.info.get("modelKey"):
        raise Forbidden("公共模型已变更或不可用")
    return model


def verify(a):
    folder = root(a)
    if a.kind == "model":
        if a.info.get("publicId"):
            from services.resource_hub import public_path
            path = public_path(public_model(a))
        else:
            path = folder / a.info["filename"]
        if not path.is_file() or sha(path) != a.digest:
            raise ValueError("模型权重缺失或指纹不符")
        return path
    manifest = json.loads((folder / "manifest.json").read_text())
    if fingerprint(manifest) != a.digest:
        raise ValueError("清单指纹不符")
    files = manifest["files"]
    if any(not (folder / k).is_file() or sha(folder / k) != v for k, v in files.items()):
        raise ValueError("数据快照内容已改变")
    for tree in ("images", "labels"):
        if any(
            f.is_file() and f.relative_to(folder).as_posix() not in files
            for f in (folder / tree).rglob("*")
            if f.suffix.lower() in (*IMG_EXTENSIONS, ".txt")
        ):
            raise ValueError("出现未登记样本")
    if yaml.safe_load((folder / "data.yaml").read_text()) != spec(folder, manifest["classes"]):
        raise ValueError("数据快照配置已改变")
    return folder / "data.yaml"


def spec(folder, classes):
    return dict(path=str(folder), train="images/train", val="images/val", names=classes, nc=len(classes))


def snapshot_data(ds, dest, parent=None, negative=False, group_sources=False, *, new_baseline=False):
    uploads = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    folder = uploads / "datasets" / str(ds.id)
    draft = folder / "raw"
    fork = folder / ".parent.json"
    splits = {}
    grouped = repair = False
    if fork.is_file():
        base = json.loads(fork.read_text())
        if not parent or parent.id != base["release"]:
            raise ValueError("派生草稿必须选择原父版本")
        splits = base["splits"]
        grouped = base.get("grouped", False)
        repair = grouped and base.get("repair", False)
    elif ds.status != "ready" or not ds.yaml_path:
        raise ValueError("请先完成数据构建")
    classes = ds.class_list()
    if not classes or len(classes) != len(set(classes)):
        raise ValueError("类别为空或重复")
    if parent and classes != parent.info["classes"]:
        raise ValueError("类别表与父版本不一致，请确认映射并另建系列")
    source = draft if splits or grouped else (uploads / ds.yaml_path).resolve().parent
    if not source.is_relative_to(folder.resolve()):
        raise ValueError("请先将外部数据导入平台")
    files = {}
    seen = {}
    counts = dict(train=0, val=0, test=0)
    for split in counts:
        for tree in ("images", "labels"):
            (dest / tree / split).mkdir(parents=True, exist_ok=True)
    if parent:
        verify(parent)
        previous = json.loads((root(parent) / "manifest.json").read_text())["files"]
        previous_split = {v: k.split("/")[1] for k, v in previous.items() if k.startswith("images/")}
    else:
        previous = {}
        previous_split = {}

    groups = {}
    if group_sources:
        # Only a declared camera prefix is evidence of capture origin.
        candidates = {im.stem.partition("__")[0] for im in (source / "images").rglob("*")
                      if im.suffix.lower() in IMG_EXTENSIONS and "__" in im.stem}
        previous_groups = parent.info.get("sourceGroups", {}) if parent else {}
        if len(candidates) < 2:
            raise ValueError("按拍摄来源划分至少需要两个来源，请使用 来源__帧号 文件名")
        holdout = {im.stem.partition("__")[0] for im in (source / "images/test").rglob("*")
                   if im.suffix.lower() in IMG_EXTENSIONS}
        available = sorted(candidates - holdout, key=lambda key: hashlib.sha256(key.encode()).digest())
        if len(available) < 2:
            raise ValueError("除独立测试集外需至少两个拍摄来源")
        cut = max(1, min(len(available)-1, round(len(available)*(ds.split_ratio or 0.8))))
        groups = {key: previous_groups.get(key, "train" if i < cut else "val") for i,key in enumerate(available)}
        groups.update({key: "test" for key in holdout})

    def add(image, label, split):
        if group_sources:
            camera, separator, frame = image.stem.partition("__")
            if not camera or not separator or not frame or camera not in groups:
                raise ValueError("全部样本需按 来源__帧号 命名，确保同一来源不会跨集合")
            if (split == "test") != (groups[camera] == "test"):
                raise ValueError("独立测试集与训练或验证集包含相同拍摄来源")
            split = groups[camera]
        if (
            image.is_symlink()
            or label.is_symlink()
            or not image.resolve().is_relative_to(source)
            or not label.resolve().is_relative_to(source)
        ):
            raise ValueError("禁止链接到数据集外部")
        if not label.is_file():
            raise ValueError(f"缺少标注 {image.name}")
        text = label.read_text(encoding="utf-8-sig").strip()
        if not text and not negative:
            raise ValueError(f"请确认负样本 {image.name}")
        for line in text.splitlines():
            tokens = line.split()
            if len(tokens) != 5 or not tokens[0].isdigit() or int(tokens[0]) >= len(classes):
                raise ValueError(f"无效的检测标注 {label.name}")
            x, y, w, h = map(float, tokens[1:])
            if not (
                0 < w <= 1
                and 0 < h <= 1
                and w / 2 - 1e-5 <= x <= 1 - w / 2 + 1e-5
                and h / 2 - 1e-5 <= y <= 1 - h / 2 + 1e-5
            ):
                raise ValueError(f"标注越界 {label.name}")
        for tree, path in (("images", image), ("labels", label)):
            rel = f"{tree}/{split}/{path.name}"
            target = dest / rel
            if target.exists():
                raise ValueError(f"文件重名 {path.name}")
            shutil.copyfile(path, target)
            digest = files[rel] = sha(target)
            if tree == "images":
                if digest in seen:
                    raise ValueError(f"重复图片 {path.name} 与 {seen[digest]}")
                if previous_split.get(digest, split) != split:
                    raise ValueError(f"样本跨集合 {path.name}")
                seen[digest] = rel
        counts[split] += 1

    for split in [""] if splits else counts:
        for image in sorted((source / "images" / split).rglob("*")):
            if image.suffix.lower() not in IMG_EXTENSIONS:
                continue
            rel = image.relative_to(source / "images" / split)
            add(
                image,
                (source / "labels" / split / rel).with_suffix(".txt"),
                split or splits.get(image.name, "train"),
            )
    if grouped:
        for image in sorted((draft / "images").iterdir()):
            if image.is_file() and image.suffix.lower() in IMG_EXTENSIONS:
                add(image, draft / "labels" / (image.stem + ".txt"), "train")
    if not counts["test"] and not splits and (draft / "images/test").is_dir() and source != draft:
        source = draft
        for image in sorted((draft / "images/test").iterdir()):
            if image.suffix.lower() in IMG_EXTENSIONS:
                add(image, draft / "labels/test" / (image.stem + ".txt"), "test")
    if parent and not counts["test"]:
        for image in (root(parent) / "images/test").iterdir():
            if image.suffix.lower() in IMG_EXTENSIONS:
                # Retain held-out files even when the draft contains only train/val.
                source = root(parent)
                add(image, source / "labels/test" / (image.stem + ".txt"), "test")
    if parent and {k: v for k, v in previous.items() if "/test/" in k} != {
        k: v for k, v in files.items() if "/test/" in k
    }:
        # A correction may only establish a separate evaluation baseline. Never
        # permit changing the held-out images, their split, or an existing series.
        def heldout(mapping):
            return {k: v for k, v in mapping.items() if k.startswith("images/test/")}
        if not repair or heldout(previous) != heldout(files):
            raise ValueError("独立测试集图片已锁定，只可在修复草稿中修正测试标注")
        if not new_baseline:
            raise ValueError("测试标注已修正，请填写未使用的新数据系列名称，保留原评测基线")
    if not counts["train"] or not counts["val"]:
        raise ValueError("训练集和验证集都不能为空")
    manifest = dict(classes=classes, files=files)
    if current_app.config.get("EDGE_V4_PREVIEW"):
        import sqlite3
        from contextlib import closing
        reviews = folder / ".annotation-reviews.sqlite3"
        reviewers = set()
        if reviews.is_file():
            with closing(sqlite3.connect(reviews.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
                for stem, sha256, raw in conn.execute("select stem, image_sha, data from reviews"):
                    if sha256 not in seen:
                        continue
                    row = json.loads(raw)
                    if not row.get("resolved"):
                        raise ValueError(f"样本 {stem} 有未解决的复核意见")
                    if row.get("reviewer"):
                        reviewers.add(row["reviewer"])
        from services.v5_labels import verify_snapshot
        decisions = verify_snapshot(ds, classes, files, seen)
        if decisions:
            manifest["labelReviews"] = decisions
            reviewers.update("user:" + str(r["reviewer"]) for r in decisions)
        manifest["sourceGroups"] = groups
        manifest["reviewers"] = sorted(reviewers)
        manifest["splitBasis"] = "按拍摄来源分组" if groups else "沿用构建或派生划分"
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    (dest / "data.yaml").write_text(yaml.safe_dump(spec(dest, classes), allow_unicode=True))
    return fingerprint(manifest), dict(
        classes=classes,
        counts=counts,
        **{k:manifest[k] for k in ("sourceGroups","reviewers","splitBasis") if k in manifest},
        added=len(files.keys() - previous.keys()),
        removed=len(previous.keys() - files.keys()),
        modified=sum(files[k] != previous[k] for k in files.keys() & previous.keys()),
    )


def publish(project, author, kind, family, source, builder, parent=None, *, commit=True):
    if not family or len(family) > 100:
        raise ValueError("请输入版本系列名，最长 100 字")
    dest = storage() / uuid.uuid4().hex
    dest.mkdir(parents=True)
    try:
        digest, info = builder(dest)
        if project:
            db.session.query(Project).filter_by(id=project).with_for_update().one()
        q = Release.query.filter_by(project=project, kind=kind, family=family)
        latest = q.order_by(Release.version.desc()).with_for_update().first()
        old = q.filter_by(digest=digest).first()
        if old:
            shutil.rmtree(dest)
            return old
        asset = Release(
            project=project,
            author=author,
            kind=kind,
            version=(latest.version + 1 if latest else 1),
            family=family,
            parent=parent,
            source=source,
            folder=dest.name,
            digest=digest,
            info=info,
        )
        db.session.add(asset)
        db.session.flush()
        db.session.add(Activity(project=project, author=author, action="发布版本", asset=asset.id))
        if commit:
            db.session.commit()
        return asset
    except Exception:
        db.session.rollback()
        shutil.rmtree(dest, ignore_errors=True)
        raise


def publish_weight(project, uid, path, family, source, info, parent=None, *, commit=True):
    def build(dest):
        if not path.is_file() or path.suffix.lower() not in (".pt", ".onnx"):
            raise ValueError("首版支持 PT 和 ONNX 单文件检测权重")
        file = dest / ("model" + path.suffix.lower())
        shutil.copyfile(path, file)
        return sha(file), dict(info, filename=file.name)

    return publish(project, uid, "model", family, source, build, parent, commit=commit)


def job_inputs(job, check=True):
    hp = job.hyperparams_dict()
    if not hp.get("snapshotId"):
        return job.dataset, None
    a = require(hp["projectId"], hp["snapshotId"], "train", "data")
    if check:
        verify(a)
    base = None
    if hp.get("parentModelId"):
        m = require(hp["projectId"], hp["parentModelId"], "train", "model")
        base = verify(m) if check else root(m) / m.info["filename"]
    from types import SimpleNamespace

    return SimpleNamespace(
        status="ready", yaml_path=str(root(a) / "data.yaml"), class_list=lambda: a.info["classes"]
    ), base


def register_training_result(job):
    hp = job.hyperparams_dict()
    pid = hp["projectId"]
    a = require(pid, hp["snapshotId"], kind="data")
    path = Path(current_app.config["UPLOAD_FOLDER"]) / job.output_weight_path
    info = dict(
        job=job.id,
        snapshotId=a.id,
        metrics=job.metrics_dict().get("latest", {}),
        classes=a.info["classes"],
        legacy=False,
        params=hp,
    )
    return publish_weight(pid, hp["createdBy"], path, a.family, job.id, info, hp.get("parentModelId"))
