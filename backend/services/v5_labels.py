"""Human-in-the-loop YOLO labels. Proposals never enter the training tree."""
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import contextmanager
from tempfile import NamedTemporaryFile
from pathlib import Path
from flask import current_app
from werkzeug.exceptions import Conflict, Forbidden

from extensions import db
from models.project import BuildRun, Release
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


def local_model(run):
    if (run.plan.get("onnx") or run.evidence.get("decoder") != "yolo11-xywh"
            or not run.evidence.get("release") or not run.plan.get("data", {}).get("classes")):
        return False
    asset = db.session.get(Release, run.evidence["release"])
    return bool(asset and asset.project == run.project and asset.kind == "model"
                and asset.info.get("build") == run.id and asset.info.get("filename") == "model.onnx"
                and asset.info.get("classes") == run.plan["data"]["classes"]
                and asset.digest == run.evidence.get("onnx"))


def project_assets(p):
    datasets = [dict(id=d.id, name=d.name, classes=d.class_list(), status=d.status)
                for d in TrainingDataset.query.filter_by(work_org=p.org).order_by(TrainingDataset.id.desc())
                if owned_project(d, p)]
    models = [dict(id=r.id, release=r.evidence["release"], labels=r.plan["data"]["classes"])
              for r in BuildRun.query.filter_by(project=p.id, org=p.org, state="ready")
              if local_model(r)]
    return dict(datasets=datasets, models=models)


def paths(raw, stem):
    if not isinstance(stem, str) or len(stem) > 260 or "\0" in stem:
        raise ValueError("请选择本数据集样本")
    if not raw.is_dir() or any(d.is_symlink() for d in (raw, raw/"images", raw/"labels")):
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
    try:
        handle = os.open(raw, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise Conflict("草稿目录已变更，请刷新") from exc
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        # A waiter may hold the old inode after a delete/re-create with the same database ID.
        if not raw.is_dir() or not os.path.samestat(os.fstat(handle), raw.stat(follow_symlinks=False)):
            raise Conflict("草稿已删除或被替换，请刷新")
        yield
    finally:
        os.close(handle)


def identity(ds):
    return ds.id, ds.work_org, ds.owner_ref, ds.create_time


def fresh(snapshot):
    row = TrainingDataset.query.filter_by(id=snapshot[0]).populate_existing().with_for_update().first()
    if row is None or identity(row) != snapshot:
        raise Conflict("草稿已删除或被替换，请重新选择")
    return row


def revision(image, label, classes):
    return rel.fingerprint([classes, rel.sha(image), rel.sha(label) if label.is_file() else None])


def capture_groups(image):
    """Conservative suggestions only. Never write a split or treat visual similarity as provenance."""
    prefix, sep, frame = image.stem.partition("__")
    if sep and prefix and frame:
        yield "来源前缀", prefix
    elif match := re.fullmatch(r"(.+?)[_.-](?:frame|帧)[_-]?\d+", image.stem, re.I):
        yield "视频帧序列", match.group(1)
    if image.stat().st_size > 12 * 1024 * 1024:
        return
    from PIL import Image
    try:
        with Image.open(image) as im:
            if im.width * im.height > 40_000_000:
                return
            im.draft("L", (32, 32))
            thumb = im.convert("L").resize((9, 8))
            pixels = thumb.tobytes()
            signature = sum((pixels[i] > pixels[i+1]) << i for i in range(71) if i % 9 != 8)
            light = sum(pixels) // (len(pixels)*16)
            yield "近似画面", f"{light}-{signature:x}"
    except (OSError, SyntaxError, Image.DecompressionBombError):
        return


def scan(p, ds):
    raw = root(ds)/"raw"
    with lock(raw):
        samples = annotation.list_annotation_samples(raw)
    checks = {r.subject: r.data for r in market.scoped(p.org, p.id, TASK).filter(
        market.ControlRecord.subject.startswith(f"{ds.id}-"))}
    classes = ds.class_list()
    counters, groups, origins = Counter(), defaultdict(list), defaultdict(list)
    for sample in samples:
        stem = sample["stem"]
        image, label = paths(raw, stem)
        key = task_key(ds, stem)
        task = checks.get(key, {})
        status = task.get("status", "open")
        digest = rel.sha(image)
        groups[digest].append(sample)
        for group in capture_groups(image):
            origins[group].append(sample)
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
    suggestions = []
    for (basis, key), group in origins.items():
        if len(group) < 2:
            continue
        splits = sorted({s["split"] for s in group})
        reference = len(suggestions)+1
        suggestions.append(dict(id=reference, basis=basis, count=len(group), splits=splits,
                                source=key if basis != "近似画面" else None))
        for item in group:
            item.setdefault("groups", []).append(reference)
            if len(splits) > 1:
                item["risks"].append(f"{basis}跨集合 · 建议组 {reference}，需核对同源泄漏")
    return dict(samples=samples, classes=counts, groups=suggestions)


def task_key(ds, stem):
    return f"{ds.id}-" + rel.fingerprint(stem)


def view(p, ds, stem):
    raw = root(ds)/"raw"
    with lock(raw):
        image, label = paths(raw, stem)
        classes = ds.class_list()
        row = market.row_for(p, TASK, task_key(ds, stem))
        stamp = revision(image, label, classes)
        preview = label_quality.sample_preview(image, label, classes)
        current = row.data if row and row.data["revision"] == stamp else dict(
            generation=row.data["generation"] if row else 0, status="open")
        return dict(preview=preview, revision=stamp, task=current, classes=classes,
                    locked=bool(row and row.data["status"] != "released"),
                    owner=current_user().is_admin or ds.owner_ref == asset_access.actor(),
                    actor=current_user().id)


def run_prediction(spec):
    import fcntl
    # A nonblocking lock on the shared upload directory serializes CPU workers per installation.
    handle = os.open(current_app.config["UPLOAD_FOLDER"], os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        completed = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("v5_predict.py").resolve())],
            env=dict(PATH=os.defpath, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                     MKL_NUM_THREADS="1", CUDA_VISIBLE_DEVICES=""),
            input=json.dumps(spec), text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20, check=True)
        return json.loads(completed.stdout)
    except BlockingIOError:
        raise Conflict("已有辅助标注正在推理，请稍后重试") from None
    except subprocess.TimeoutExpired:
        raise ValueError("辅助标注超时，未写入建议，请缩小图片或稍后再试") from None
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        raise ValueError("辅助标注未成功，请检查图片与已验证的自训模型") from None
    finally:
        os.close(handle)


def predict(p, classes, image, image_hash, build_id, threshold):
    """Only permission-checked, immutable P4 run artifacts with the verified decoder."""
    numeric(threshold, .01, 1)
    numeric(build_id, 1, 2**31, True)
    run = BuildRun.query.filter_by(id=build_id, project=p.id, org=p.org, state="ready").first()
    if not run or not local_model(run):
        raise ValueError("仅支持本项目已验证的自训 YOLO11 检测构建")
    asset = rel.require(p.id, run.evidence["release"], "use", "model")
    path = rel.verify(asset)
    labels = tuple(run.plan["data"]["classes"])
    check(bool(set(labels) & set(classes)), "标签名称不匹配，请先核对类别映射")
    check(image.stat().st_size <= 12*1024*1024, "建议框仅支持 12 MB 以内的图片")
    result = run_prediction(dict(image=str(image.resolve()), model=str(path.resolve()), classes=len(labels),
                                 imageHash=image_hash, modelHash=asset.digest, threshold=threshold))
    h, w, items = result["height"], result["width"], result["items"]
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
    raw, snapshot = root(ds)/"raw", identity(ds)
    key = task_key(ds, stem)
    proposal = {}
    if action == "predict":
        # Validate the claim and exact version before allocating any inference resources.
        with lock(raw):
            ds = fresh(snapshot)
            classes = ds.class_list()
            image, label = paths(raw, stem)
            row = market.row_for(p, TASK, key)
            if not row or row.data.get("author") != actor or row.data["status"] not in ("claimed", "proposed"):
                raise Forbidden("请先本人领取样本")
            if (type(body.get("generation")) is not int or row.data["generation"] != body["generation"]
                    or body.get("revision") != row.data["revision"] or
                    row.data["revision"] != revision(image, label, classes)):
                raise Conflict("样本或建议已更新，请重新载入")
            check(len(annotation.read_yolo_labels(label, classes)) <= 500, "超过 500 个框，请回原工作台")
            image_hash = rel.sha(image)
        db.session.rollback()
        proposal = predict(p, classes, image, image_hash, body.get("model"), body.get("threshold"))
        db.session.rollback()
        from routes.projects import project_for
        from security import has_perm
        project_for(p.id)
        if not has_perm(current_user(), "ai:training:edit"):
            raise Forbidden("项目或标注权限已变更")
        run = BuildRun.query.filter_by(id=body["model"], project=p.id, org=p.org, state="ready").first()
        if not run or not local_model(run) or run.evidence["onnx"] != proposal["source"]["digest"]:
            raise Conflict("推理期间模型状态已变化，请重新选择")
    with lock(raw):
        db.session.rollback()
        ds = fresh(snapshot)
        if not owned_project(ds, p):
            raise Forbidden("项目或标注权限已变更")
        image, label = paths(raw, stem)
        classes = ds.class_list()
        stamp = revision(image, label, classes)
        if stamp != body.get("revision"):
            raise Conflict("标注已被其他人修改，请重新载入样本")
        row = market.row_for(p, TASK, key)
        prior = row.data if row and row.data["revision"] == stamp else {}
        task = dict(prior, revision=stamp, stem=stem)
        large = len(annotation.read_yolo_labels(label, classes)) > 500
        if large and action != "release":
            raise ValueError("超过 500 个框，请在原标注工作台处理")
        if action == "release":
            asset_access.require_owner(ds)
            check(large and row and row.data.get("status") != "released", "仅支持解除超大标注的历史任务")
            task = dict(revision=stamp, stem=stem, status="released", author=actor)
        elif action == "claim":
            check(classes and len(classes) == len(set(classes)), "请先配置唯一的类别表")
            if prior.get("status") in ("claimed", "proposed"):
                raise Conflict("此样本已被领取，请先完成或退回当前任务")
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
            if actor == prior["author"]:
                raise Forbidden("请由另一位数据集负责人或平台管理员独立复核，不能自审")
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
    row = tasks.filter_by(subject=task_key(ds, stem)).first() if tasks is not None else None
    return bool(row and row.data.get("status") != "released")


def verify_snapshot(ds, classes, files, seen):
    """Bind the frozen label bytes to the version that received human review."""
    tasks = tasks_for(ds)
    if tasks is None:
        return []
    result = []
    for row in tasks.order_by(market.ControlRecord.subject).with_for_update():
        task = row.data
        if task["status"] == "released":
            continue
        if task["status"] in ("accepted", "negative") and task["author"] == task.get("reviewer"):
            raise ValueError(f"样本 {task['stem']} 请由其他审核人交叉复核")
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

def edit_original(ds, stem, body, *, delete=False):
    """Serialize legacy updates with proposals and deletion, retaining the old label until commit."""
    raw = root(ds)/"raw"
    snapshot = identity(ds)
    with lock(raw):
        db.session.rollback()
        ds = fresh(snapshot)
        asset_access.require_owner(ds)
        image, label = paths(raw, stem)
        classes = ds.class_list()
        if not delete and not classes:
            raise ValueError("请先在数据集中配置类别名称")
        if "revision" in body and body["revision"] != revision(image, label, classes):
            raise Conflict("此样本已更新，请重新载入再保存")
        if in_review(ds, stem):
            raise Conflict("此图已进入辅助标注流程，请在应用商城与质量中复核修改")
        old = label.read_bytes() if label.is_file() else None
        try:
            if delete:
                label.unlink(missing_ok=True)
                count = 0
            else:
                count = annotation.write_yolo_labels(label, body.get("boxes") or [], classes)
            stamp = revision(image, label, classes)
            stats = annotation.annotation_stats(raw)
            ds.status = "draft"
            db.session.commit()
        except Exception:
            db.session.rollback()
            if old is None:
                label.unlink(missing_ok=True)
            else:
                label.write_bytes(old)
            raise
        return dict(stem=stem, boxCount=count, revision=stamp, stats=stats)
