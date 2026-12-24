"""Image-only application evaluation. No sinks, tracker state, or threshold search."""
import math
import time
from contextlib import closing
from pathlib import Path

from flask import current_app

from industrial.evaluate import overlap
from services import releases as rel
from services.pipeline_preview import _decode
from services.pipeline_runtime import prepare_graph
from services.pipeline_schema import validate_dag
from services.project_deploy import pinned

# Reject unsupported operators instead of silently skipping part of an application.
STILL = {
    "source.image", "source.rtsp", "detect.yolo", "logic.result", "output.image",
    "logic.belt", "logic.rotate", "logic.orient", "logic.relative_size", "logic.shape",
    "logic.nested_review", "logic.confidence_bands", "logic.roi", "logic.crop",
    "logic.resize", "logic.region_crop", "logic.confidence", "logic.classes",
    "logic.join", "logic.merge", "logic.scale", "logic.count", "logic.sort_box",
}


def plan(pid, version, output, classes):
    norm = validate_dag(version.dag(), phase=3)
    unsupported = {n["type"] for n in norm["nodes"].values()} - STILL
    if unsupported or norm["mode"] != "classic" or not norm["detectIds"]:
        raise ValueError("仅支持本地单帧检测，无法评测节点 " + ", ".join(sorted(unsupported)))
    if norm["nodes"].get(output, {}).get("type") != "output.image":
        raise ValueError("请选择图像输出节点")
    models = {}
    for key in norm["detectIds"]:
        config = norm["nodes"][key]["config"]
        if not config.get("releaseId"):
            raise ValueError("请先绑定项目模型版本")
        model = rel.require(pid, config["releaseId"], kind="model")
        if not classes or model.info.get("classes") != classes:
            raise ValueError("模型与验证集类别或顺序不一致，请选择对应版本")
        models[key] = dict(id=model.id, sha256=model.digest, conf=config.get("conf"), nms=config.get("nms"))
    spec = dict(version=version.version, versionId=version.id, output=output, models=models,
                graph=rel.fingerprint(version.dag()))
    return spec, norm


def score(targets, boxes, classes):
    # Match each ground truth at most once. Ties prefer the first annotation.
    predictions = []
    for b in boxes:
        c = b["classId"]
        x, y, r, s = map(float, b["bbox"])
        conf = float(b["confidence"])
        if not (c in range(len(classes)) and x < r and y < s and 0 <= conf <= 1
                and all(map(math.isfinite, (x, y, r, s)))):
            raise ValueError("预测类别、坐标或置信度无效")
        predictions.append(dict(classId=int(c), bbox=[x, y, r, s], confidence=conf))
    predictions.sort(key=lambda b: -b["confidence"])
    used = set()
    for pred in predictions:
        candidates = ((overlap(pred["bbox"], t["bbox"]), i) for i, t in enumerate(targets)
                      if i not in used and t["classId"] == pred["classId"])
        iou, index = max(candidates, key=lambda p: p[0], default=(0, None))
        if iou >= .5:
            used.add(index)
            pred.update(match=index, iou=iou)
    return dict(tp=len(used), fp=len(predictions)-len(used), fn=len(targets)-len(used),
                missed=[i for i in range(len(targets)) if i not in used], boxes=predictions)


def summary(rows):
    tp, fp, fn = (sum(row[k] for row in rows) for k in ("tp", "fp", "fn"))
    negatives = [r for r in rows if not r["tp"] + r["fn"]]
    return dict(tp=tp, fp=fp, fn=fn, images=len(rows), negative=len(negatives),
                falseImages=sum(r["fp"] > 0 for r in negatives),
                fpImages=sum(r["fp"] > 0 for r in rows), fnImages=sum(r["fn"] > 0 for r in rows),
                precision=tp / (tp+fp) if tp+fp else None, recall=tp / (tp+fn) if tp+fn else None)


def evaluate(pid, data, spec, norm, progress):
    from inference import detect_image

    models = pinned(pid, norm, False)
    with closing(prepare_graph(current_app._get_current_object(), norm, models)) as graph:
        for i, key in enumerate(data.keys, 1):
            progress(i)
            raw, image = data.image(i)
            frame = _decode(raw)
            h, w = frame.shape[:2]
            targets = data.labels(image, w, h)
            # A dataset is not a video. Each image must run independently of adjacent frames.
            graph.state.clear()
            start = time.perf_counter()
            graph.tick(raw, frame, time.monotonic(), detect_image, lambda k, t, p: p, debug=True)
            packet = graph.outputs[spec["output"]]
            if not packet.ready or not packet.image:
                raise ValueError("输出节点未生成有效结果，无法计分，请检查分支条件")
            row = score(targets, packet.boxes, data.classes)
            row.update(position=i, name=Path(key).name, width=w, height=h, targets=targets,
                       ms=round((time.perf_counter()-start)*1000, 2))
            yield row
