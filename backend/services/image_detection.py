"""Per-job and per-model still-image inference. No changes to video / training."""
import base64
import json
import math
import os
import re
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

DEFAULTS = dict(mode="standard", mainSize=960, fallbackSizes=[480, 640],
                confidence=0.25, suspectConfidence=0.15, iou=0.75,
                crossClass=False, showSuspects=True)


def defaults_for(owner):
    job = hasattr(owner, "job_name")
    if not job:
        path = (owner.file_path or "").lower()
        if ((owner.task or "object-detection") != "object-detection"
                or (owner.library or "ultralytics").lower() != "ultralytics"
                or not path.endswith(".pt") or "yolov5" in path):
            return None
    if job:
        names = owner.dataset.class_list() if owner.dataset else []
        text = owner.job_name
    else:
        names = []
        text = " ".join([owner.model_name or "", owner.model_key or ""])
    ship = ({"矿石船", "普通货船", "散货船"}.issubset(names)
            or bool(re.search(r"船舶|货轮|船只|(?:^|[-_ ])ships?(?:$|[-_ ])", text, re.I)))
    return {**DEFAULTS, "mode": "smart" if ship else "standard", "crossClass": ship}


def validate(options):
    if not isinstance(options, dict) or set(options) != set(DEFAULTS):
        raise ValueError("图片推理参数不完整或包含未知字段")
    if options["mode"] not in ("standard", "smart", "fixed"):
        raise ValueError("不支持的图片推理模式")
    sizes = options["fallbackSizes"]
    if not isinstance(sizes, list) or not 1 <= len(sizes) <= 3:
        raise ValueError("请选择 1 至 3 个补检尺寸")
    sizes = [options["mainSize"], *sizes]
    if any(type(v) is not int or not 320 <= v <= 1280 or v % 32 for v in sizes):
        raise ValueError("尺寸必须为 320 至 1280 之间的 32 的倍数")
    if len(set(sizes[1:])) != len(sizes[1:]) or (options["mode"] == "smart" and sizes[0] in sizes[1:]):
        raise ValueError("主检测与各补检尺寸不能重复")
    for field in ("confidence", "suspectConfidence", "iou"):
        v = options[field]
        if type(v) not in (int, float) or not 0.01 <= v <= 1:
            raise ValueError("置信度与 IoU 必须在 0.01 到 1 之间")
    for field in ("crossClass", "showSuspects"):
        if type(options[field]) is not bool:
            raise ValueError("开关参数必须为布尔值")
    if (options["mode"] == "smart" and options["showSuspects"]
            and options["suspectConfidence"] >= options["confidence"]):
        raise ValueError("疑似阈值必须低于正常阈值")
    return options


def _path(root, owner):
    kind = "job" if hasattr(owner, "job_name") else "model"
    return Path(root) / "inference-settings" / f"{kind}-{int(owner.id)}.json"


def load(root, owner):
    default = defaults_for(owner)
    if default is None:
        return None
    try:
        return validate(json.loads(_path(root, owner).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return default


def save(root, owner, options):
    if defaults_for(owner) is None:
        raise ValueError("仅支持 Ultralytics PT 目标检测权重")
    validate(options)
    file = _path(root, owner)
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=file.parent, delete=False) as f:
        tmp = Path(f.name)
        json.dump(options, f)
    try:
        os.replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)
    return options


def settings_response(owner, *, update=False):
    from flask import current_app, jsonify, request
    root = current_app.config["UPLOAD_FOLDER"]
    try:
        data = (save(root, owner, request.get_json(silent=True)) if update
                else load(root, owner))
        return jsonify(code=0, data=data)
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400


def for_request(root, owner, form):
    # UI drafts are request-local. Saving a default requires edit permission.
    if "inferenceOptions" in form:
        if defaults_for(owner) is None:
            raise ValueError("当前模型不支持多尺度补检")
        try:
            options = json.loads(form["inferenceOptions"])
        except ValueError as exc:
            raise ValueError("无效的图片推理参数") from exc
        return validate(options)
    options = load(root, owner)
    if options and form.get("conf"):
        conf = float(form["conf"])
        if not math.isfinite(conf) or not 0 <= conf <= 1:
            raise ValueError("置信度应在 0 到 1 之间")
        options["confidence"] = conf
        if conf <= options["suspectConfidence"]:
            options["showSuspects"] = False
    return options


def _iou(a, b):
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = width * height
    union = ((a[2]-a[0]) * (a[3]-a[1]) + (b[2]-b[0]) * (b[3]-b[1]) - area)
    return area / union if union > 0 else 0


def check_stability(raw, result, predict):
    """Two optional still-image probes. Keep original scores, boxes and count intact."""
    import cv2
    import numpy as np

    rows = result["detections"]
    counts = [0] * len(rows)
    if rows:
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("无法解析复核图片")
        height, width = image.shape[:2]
        for scale, brightness in ((1., .75), (.8, 1.12)):
            view = image if scale == 1 else cv2.resize(
                image, (max(1, round(width*scale)), max(1, round(height*scale))),
                interpolation=cv2.INTER_AREA)
            ok, encoded = cv2.imencode(".png", cv2.convertScaleAbs(view, alpha=brightness))
            if not ok:
                raise ValueError("复核图片编码失败")
            other = predict(encoded.tobytes())["detections"]
            sx, sy = width/view.shape[1], height/view.shape[0]
            pairs = []
            for j, item in enumerate(other):
                box = [v*s for v, s in zip(item["bbox"], (sx, sy, sx, sy))]
                for i, row in enumerate(rows):
                    if row["classId"] == item["classId"]:
                        score = _iou(row["bbox"], box)
                        if score >= .5:
                            pairs.append((score, i, j))
            used, taken = set(), set()
            for _, i, j in sorted(pairs, reverse=True):
                if i not in used and j not in taken:
                    counts[i] += 1
                    used.add(i)
                    taken.add(j)
    for row, count in zip(rows, counts):
        row["reviewMatches"] = count
    result["stability"] = dict(repeated=counts.count(2), partial=counts.count(1),
                               missed=counts.count(0), probes=2 if rows else 0)


def select_boxes(predict, options):
    """predict(size, threshold) returns xyxy, confidence, class rows in original pixels."""
    sizes = [options["mainSize"], *options["fallbackSizes"]]
    conf = options["confidence"]
    for index, size in enumerate(sizes):
        last = index == len(sizes) - 1
        low = options["suspectConfidence"] if last and options["showSuspects"] else conf
        rows = predict(size, low)
        accepted = [i for i, row in enumerate(rows) if row[4] >= conf]
        if accepted or last:
            break
    candidates = accepted or [i for i, row in enumerate(rows) if row[4] >= low]
    kept = []
    for i in sorted(candidates, key=lambda idx: -rows[idx][4]):
        if options["crossClass"] and any(
            rows[i][5] != rows[j][5] and _iou(rows[i], rows[j]) >= options["iou"]
            for j in kept
        ):
            continue
        kept.append(i)
    return (kept if accepted else [], [] if accepted else kept,
            sizes[:index+1], len(candidates)-len(kept))


# Ultralytics reuses mutable predictor arguments. Isolate the variable-size PT
# predictor from the regular camera/ONNX cache and serialize access per worker.
_predict_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load_pt(path, mtime_ns, mode):
    from ultralytics import YOLO
    return YOLO(path)


def _draw_suspects(img, suspects):
    from PIL import Image, ImageDraw, ImageFont
    canvas = Image.fromarray(img[:, :, ::-1])
    pen = ImageDraw.Draw(canvas)
    width = max(2, round(canvas.width / 470))
    font = None
    for path in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 str(Path.home() / ".config/Ultralytics/Arial.Unicode.ttf"),
                 "/System/Library/Fonts/PingFang.ttc", "msyh.ttc"):
        try:
            font = ImageFont.truetype(path, max(16, width * 6))
            break
        except OSError:
            continue
    yellow = "#ffce36"
    for det in suspects:
        x, y, r, b = map(round, det["bbox"])
        for x1 in range(x, r, width * 6):
            for yy in (y, b):
                pen.line((x1, yy, min(r, x1 + width * 4), yy), yellow, width)
        for y1 in range(y, b, width * 6):
            for xx in (x, r):
                pen.line((xx, y1, xx, min(b, y1 + width * 4)), yellow, width)
        title = f"疑似 {det['className']}" if font else "Review"
        title += f" {det['confidence']:.1%}"
        left, top, right, bottom = pen.textbbox((0, 0), title, font=font)
        tx = max(0, min(x, canvas.width-right-8))
        ty = max(0, y-bottom-8)
        pen.rectangle((tx, ty, tx+right+8, ty+bottom+8), fill=yellow)
        pen.text((tx+4, ty+4), title, font=font, fill="#161b26")
    import numpy as np
    return np.asarray(canvas)[:, :, ::-1]


def smart_predict(weight, image_bytes, options, draw=True):
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("无法解析图片")
    path = Path(weight).resolve()
    result = None
    rows = None

    fixed = options["mode"] == "fixed"

    def predict(size, conf):
        nonlocal result, rows
        kwargs = dict(rect=False, iou=options["iou"]) if fixed else {}
        result = model.predict(img, imgsz=size, conf=conf, verbose=False, **kwargs)[0]
        rows = result.boxes.data.tolist()
        return rows

    with _predict_lock:
        model = _load_pt(str(path), path.stat().st_mtime_ns, options["mode"])
        if model.task != "detect":
            raise ValueError("智能补检仅支持目标检测权重")
        if fixed:
            # One square input, per-class NMS. No fallback pass or suspect labels.
            boxes = predict(options["mainSize"], options["confidence"])
            ids, pending, sizes, removed = list(range(len(boxes))), [], [options["mainSize"]], 0
        else:
            ids, pending, sizes, removed = select_boxes(predict, options)

    def describe(i):
        row = rows[i]
        cls = int(row[5])
        return dict(className=result.names[cls], classId=cls, confidence=round(row[4], 4),
                    bbox=[round(v, 1) for v in row[:4]])

    suspects = [describe(i) for i in pending]
    image = None
    if draw:
        plotted = result[ids].plot() if ids else img
        if suspects:
            plotted = _draw_suspects(plotted, suspects)
        ok, buf = cv2.imencode(".jpg", plotted, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            raise ValueError("检测结果编码失败")
        image = base64.b64encode(buf).decode()
    return dict(detections=[describe(i) for i in ids], count=len(ids),
                suspects=suspects, suspectCount=len(suspects), imageBase64=image,
                width=img.shape[1], height=img.shape[0],
                inference=dict(mode=options["mode"], sizes=sizes, removed=removed,
                               confidence=options["confidence"]))
