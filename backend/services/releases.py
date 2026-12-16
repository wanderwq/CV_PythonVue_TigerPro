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
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve().parent / ".ai-releases"


def sha(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def accessible(grant):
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
    if not a or (kind and a.kind != kind) or action not in rights(project, a):
        raise Forbidden("未获得指定版本的操作权限，或授权已失效")
    return a


def root(a):
    return storage() / a.folder


def verify(a):
    folder = root(a)
    if a.kind == "model":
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


def snapshot_data(ds, dest, parent=None, negative=False):
    uploads = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    folder = uploads / "datasets" / str(ds.id)
    draft = folder / "raw"
    fork = folder / ".parent.json"
    splits = {}
    if fork.is_file():
        base = json.loads(fork.read_text())
        if not parent or parent.id != base["release"]:
            raise ValueError("派生草稿必须选择原父版本")
        splits = base["splits"]
    elif ds.status != "ready" or not ds.yaml_path:
        raise ValueError("请先完成数据构建")
    classes = ds.class_list()
    if not classes or len(classes) != len(set(classes)):
        raise ValueError("类别为空或重复")
    if parent and classes != parent.info["classes"]:
        raise ValueError("类别表与父版本不一致，请确认映射并另建系列")
    source = draft if splits else (uploads / ds.yaml_path).resolve().parent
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

    def add(image, label, split):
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
        raise ValueError("独立测试集已锁定")
    if not counts["train"] or not counts["val"]:
        raise ValueError("训练集和验证集都不能为空")
    manifest = dict(classes=classes, files=files)
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    (dest / "data.yaml").write_text(yaml.safe_dump(spec(dest, classes), allow_unicode=True))
    return fingerprint(manifest), dict(
        classes=classes,
        counts=counts,
        added=len(files.keys() - previous.keys()),
        removed=len(previous.keys() - files.keys()),
        modified=sum(files[k] != previous[k] for k in files.keys() & previous.keys()),
    )


def publish(project, author, kind, family, source, builder, parent=None):
    if not family or len(family) > 100:
        raise ValueError("请输入版本系列名，最长 100 字")
    dest = storage() / uuid.uuid4().hex
    dest.mkdir(parents=True)
    try:
        digest, info = builder(dest)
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
        db.session.commit()
        return asset
    except Exception:
        db.session.rollback()
        shutil.rmtree(dest, ignore_errors=True)
        raise


def publish_weight(project, uid, path, family, source, info, parent=None):
    def build(dest):
        if not path.is_file() or path.suffix.lower() not in (".pt", ".onnx"):
            raise ValueError("首版支持 PT 和 ONNX 单文件检测权重")
        file = dest / ("model" + path.suffix.lower())
        shutil.copyfile(path, file)
        return sha(file), dict(info, filename=file.name)

    return publish(project, uid, "model", family, source, build, parent)


def job_inputs(job, check=True):
    hp = job.hyperparams_dict()
    if not hp.get("snapshotId"):
        return job.dataset, None
    a = require(hp["projectId"], hp["snapshotId"], kind="data")
    if check:
        verify(a)
    base = None
    if hp.get("parentModelId"):
        m = require(hp["projectId"], hp["parentModelId"], "copy", "model")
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
