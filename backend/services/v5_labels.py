"""Human-in-the-loop YOLO labels. Proposals never enter the training tree."""
from collections import Counter, defaultdict
from contextlib import contextmanager
from tempfile import NamedTemporaryFile
from pathlib import Path
from flask import current_app
from werkzeug.exceptions import Conflict, Forbidden

from extensions import db
from models.project import BuildRun
from models.training import TrainingDataset
from security import current_user
from services import asset_access, dataset_annotation as annotation, label_quality, releases as rel
from services import resource_hub as hub, v5_market as market
from services.v5_evaluation import check, numeric

TASK = "v5-label"


def root(ds):
    return Path(current_app.config["UPLOAD_FOLDER"]) / "datasets" / str(ds.id)


def owned_project(ds, p):
    folder = root(ds)
    marker = folder / ".project"
    return (ds.work_org == p.org and ds.format != "import" and not folder.is_symlink()
            and marker.is_file() and not marker.is_symlink() and marker.read_text().strip() == str(p.id)
            and not (folder / ".review-only").exists())


def get(p, did):
    ds = db.session.get(TrainingDataset, did)
    if not ds or not owned_project(ds, p):
        raise Forbidden("请选择本项目的可编辑数据集")
    return ds


def project_assets(p):
    datasets = [dict(id=d.id, name=d.name, classes=d.class_list(), status=d.status)
                for d in TrainingDataset.query.filter_by(work_org=p.org).order_by(TrainingDataset.id.desc())
                if owned_project(d, p)]
    models = [dict(id=r.id, release=r.evidence["release"], labels=r.plan["data"]["classes"])
              for r in BuildRun.query.filter_by(project=p.id, org=p.org, state="ready")
              if r.evidence.get("decoder") == "yolo11-xywh" and r.evidence.get("release")
              and r.plan.get("data", {}).get("classes")]
    return dict(datasets=datasets, models=models)


def paths(raw, stem):
    if not isinstance(stem, str) or len(stem) > 260 or "\0" in stem:
        raise ValueError("请选择本数据集样本")
    if any(d.is_symlink() for d in (raw, raw/"images", raw/"labels")):
        raise ValueError("样本目录无效")
    image = annotation.get_sample_image_path(raw, stem)
    label = annotation.get_sample_label_path(raw, stem)
    for path in (image, label):
        if path.is_symlink() or path.resolve() != raw.resolve()/path.relative_to(raw):
            raise ValueError("样本路径无效")
    return image, label


@contextmanager
def lock(raw):
    # Cross-process lock on the draft directory, shared with the original editor.
    import fcntl
    import os
    handle = os.open(raw, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        os.close(handle)


def revision(image, label, classes):
    return rel.fingerprint([classes, rel.sha(image), rel.sha(label) if label.is_file() else None])


def scan(p, ds):
    raw = root(ds)/"raw"
    samples = annotation.list_annotation_samples(raw)
    checks = {r.subject: r.data for r in market.scoped(p.org, p.id, TASK).filter(
        market.ControlRecord.subject.startswith(f"{ds.id}-"))}
    classes = ds.class_list()
    counters, groups = Counter(), defaultdict(list)
    for sample in samples:
        stem = sample["stem"]
        image, label = paths(raw, stem)
        key = task_key(ds, stem)
        task = checks.get(key, {})
        status = task.get("status", "open")
        digest = rel.sha(image)
        groups[digest].append(sample)
        if task and task["revision"] != rel.fingerprint(
                [classes, digest, rel.sha(label) if label.is_file() else None]):
            status = "stale"
        level, reason, _ = label_quality.check_labels(label, classes)
        risks = [reason] if level and status != "negative" else []
        boxes = annotation.read_yolo_labels(label, classes)
        counters.update(b["className"] for b in boxes)
        if any(min(b["w"], b["h"]) < .01 or b["w"]*b["h"] > .95 for b in boxes):
            risks.append("异常尺寸")
        if status == "proposed" and len(task["boxes"]) > len(boxes):
            risks.append("建议框多于原标注，疑似漏标")
        if status == "stale":
            risks.append("图片、标签或类别表已变更，请重新领取")
        sample.update(risks=risks, status=status)
    for group in groups.values():
        if len(group) > 1:
            issue = "跨集合内容重复" if len({s["split"] for s in group}) > 1 else "图片内容重复"
            for item in group:
                item["risks"].append(issue)
    counts = [dict(name=c, total=counters[c], rare=counters[c]*10 < max(counters.values(), default=0))
              for c in classes]
    return dict(samples=samples, classes=counts)


def task_key(ds, stem):
    return f"{ds.id}-" + rel.fingerprint(stem)


def view(p, ds, stem):
    image, label = paths(root(ds)/"raw", stem)
    classes = ds.class_list()
    with lock(root(ds)/"raw"):
        row = market.row_for(p, TASK, task_key(ds, stem))
        stamp = revision(image, label, classes)
        preview = label_quality.sample_preview(image, label, classes)
        current = row.data if row and row.data["revision"] == stamp else dict(
            generation=row.data["generation"] if row else 0, status="open")
        return dict(preview=preview, revision=stamp, task=current, classes=classes,
                    owner=current_user().is_admin or ds.owner_ref == asset_access.actor(),
                    actor=current_user().id)


def predict(p, ds, image, build_id, threshold):
    """Only permission-checked, immutable P4 run artifacts with the verified decoder."""
    from services import builds, pipeline_preview, se5_detection
    numeric(threshold, .01, 1)
    numeric(build_id, 1, 2**31, True)
    run = BuildRun.query.filter_by(id=build_id, project=p.id, org=p.org, state="ready").first()
    if not run or run.evidence.get("decoder") != "yolo11-xywh":
        raise ValueError("请选择已验证的 YOLO11 检测构建")
    asset = rel.require(p.id, run.evidence["release"], "use", "model")
    if run.plan.get("onnx"):
        builds.onnx_source(p.id, asset.id)
    check(asset.info.get("filename") == "model.onnx" and run.evidence["onnx"] == asset.digest,
          "模型版本与验证记录不一致")
    path = rel.verify(asset)
    labels = tuple(run.plan["data"]["classes"])
    classes = ds.class_list()
    check(bool(set(labels) & set(classes)), "标签名称不匹配，请先核对类别映射")
    check(image.stat().st_size <= pipeline_preview.MAX_BYTES, "建议框仅支持 12 MB 以内的图片")
    frame = pipeline_preview._decode(image.read_bytes())
    h, w = frame.shape[:2]
    session = pipeline_preview._image_session(str(path), asset.digest, labels)
    items = se5_detection._predict(session, frame, threshold, .7, input_name=session.get_inputs()[0].name)
    boxes = []
    for item in items:
        label = labels[item["classId"]]
        if label not in classes:
            continue
        x, y, x2, y2 = item["bbox"]
        boxes.append(dict(classId=classes.index(label), className=label, confidence=item["confidence"],
                          cx=(x+x2)/2/w, cy=(y+y2)/2/h, w=(x2-x)/w, h=(y2-y)/h))
    return dict(boxes=boxes, source=dict(build=run.id, threshold=threshold,
                                        release=asset.id, digest=asset.digest, ignored=len(items)-len(boxes)))


def install(label, boxes, classes, negative):
    check(isinstance(boxes, list) and len(boxes) <= 500 and bool(boxes) != negative,
          "请提交 1 到 500 个框，或明确确认无目标")
    check(classes and len(classes) == len(set(classes)), "请先配置唯一的类别表")
    for box in boxes:
        check(isinstance(box, dict), "标注格式错误")
        numeric(box.get("classId"), 0, len(classes)-1, True)
        for field in ("cx", "cy", "w", "h"):
            numeric(box.get(field), 0, 1)
        check(box["w"] > 0 and box["h"] > 0, "标注框宽高必须大于零")
    label.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=label.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        if boxes:
            annotation.write_yolo_labels(path, boxes, classes)
            level, reason, _ = label_quality.check_labels(path, classes)
            check(not level, reason)
        path.replace(label)
    finally:
        path.unlink(missing_ok=True)


def update(p, ds, body):
    actor = current_user().id
    stem, action = body.get("stem"), body.get("action")
    raw, classes = root(ds)/"raw", ds.class_list()
    image, label = paths(raw, stem)
    key = task_key(ds, stem)
    # Inference should not hold the write lock or implicitly accept suggestions.
    proposal = predict(p, ds, image, body.get("model"), body.get("threshold")) if action == "predict" else {}
    with lock(raw):
        stamp = revision(image, label, classes)
        if stamp != body.get("revision"):
            raise Conflict("标注已被其他人修改，请重新载入样本")
        row = market.row_for(p, TASK, key)
        prior = row.data if row and row.data["revision"] == stamp else {}
        task = dict(prior, revision=stamp, stem=stem)
        if action == "claim":
            if prior.get("status") in ("claimed", "proposed") and actor != prior["author"] and not current_user().is_admin:
                raise Conflict("此样本已被领取，请选择其他样本")
            task = dict(revision=stamp, stem=stem, status="claimed", author=actor)
        elif action in ("predict", "propose"):
            if actor != prior.get("author") or prior.get("status") not in ("claimed", "proposed"):
                raise Conflict("请先领取此样本")
            if action == "propose":
                boxes = body.get("boxes")
                check(isinstance(boxes, list) and len(boxes) <= 500, "请核对建议框")
                check(all(isinstance(box, dict) and set(box) <= {
                    "className", "classId", "cx", "cy", "h", "w", "confidence"} for box in boxes), "建议框字段错误")
                for box in boxes:
                    numeric(box.get("classId"), 0, len(classes)-1, True)
                    for field in ("cx", "cy", "w", "h"):
                        numeric(box.get(field), 0, 1)
                proposal = dict(boxes=boxes)
            task.update(status="proposed", **proposal)
        elif action == "return":
            if prior.get("author") != actor:
                asset_access.require_owner(ds)
            if prior.get("status") not in ("claimed", "proposed"):
                raise Conflict("只能退回已领取的样本")
            task.update(status="returned", reason=hub.text(body.get("reason"), 150))
        elif action in ("accept", "negative"):
            asset_access.require_owner(ds)
            if prior.get("status") != "proposed":
                raise Conflict("请先提交建议，复核后再写入数据集")
            if action == "negative" and body.get("confirmed") is not True:
                raise ValueError("必须明确确认无目标")
            if action == "accept" and not prior["boxes"]:
                raise ValueError("没有建议框，请补画或确认负样本")
            task.update(status="negative" if action == "negative" else "accepted", reviewer=actor)
        else:
            raise ValueError("未知标注操作")
        data = market.transition(p, TASK, key, row, body.get("generation"), task)
        db.session.flush()
        old = label.read_bytes() if label.is_file() else None
        changed = False
        try:
            if action in ("accept", "negative"):
                install(label, [] if action == "negative" else task["boxes"], classes, action == "negative")
                changed = True
                data["revision"] = revision(image, label, classes)
                market.scoped(p.org, p.id, TASK).filter_by(subject=key).update(
                    dict(data=data), synchronize_session=False)
                ds.status = "draft"
            hub.record(p.id, "标注复核", sample=key, actionName=action, dataset=ds.id,
                       generation=data["generation"], source=task.get("source"), revision=data["revision"])
            db.session.commit()
        except Exception:
            db.session.rollback()
            if changed:
                if old is None:
                    label.unlink(missing_ok=True)
                else:
                    label.write_bytes(old)
            raise
    return data


def tasks_for(ds):
    marker = root(ds)/".project"
    if not getattr(ds, "work_org", None) or not marker.is_file() or marker.is_symlink():
        return None
    pid = marker.read_text().strip()
    if not pid.isdigit():
        raise ValueError("数据集缺少项目归属")
    return market.scoped(ds.work_org, int(pid), TASK).filter(
        market.ControlRecord.subject.startswith(f"{ds.id}-"))


def in_review(ds, stem):
    if not current_app.config.get("EDGE_V4_PREVIEW"):
        return False
    tasks = tasks_for(ds)
    return tasks is not None and tasks.filter_by(subject=task_key(ds, stem)).first() is not None


def verify_snapshot(ds, classes, files, seen):
    """Bind the frozen label bytes to the version that received human review."""
    tasks = tasks_for(ds)
    if tasks is None:
        return []
    result = []
    for row in tasks.order_by(market.ControlRecord.subject).with_for_update():
        task = row.data
        stem = task["stem"]
        try:
            image, label = paths(root(ds)/"raw", stem)
        except FileNotFoundError:
            raise ValueError(f"复核样本 {stem} 已移除，请先核实来源") from None
        if task["status"] not in ("negative", "accepted"):
            raise ValueError(f"样本 {stem} 尚未通过标注复核")
        digest = rel.sha(image)
        if digest not in seen or revision(image, label, classes) != task["revision"]:
            raise ValueError(f"复核后样本 {stem} 已变更，请重新领取并复核")
        target = Path(seen[digest].replace("images/", "labels/", 1)).with_suffix(".txt").as_posix()
        if not label.is_file() or rel.sha(label) != files.get(target):
            raise ValueError(f"样本 {stem} 的构建标签与复核版本不同，请重新构建")
        result.append(dict(image=digest, reviewer=task["reviewer"], author=task["author"],
                           generation=task["generation"], source=task.get("source"),
                           revision=task["revision"], negative=task["status"] == "negative"))
    return result
