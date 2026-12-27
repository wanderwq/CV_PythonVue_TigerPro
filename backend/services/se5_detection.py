"""SE5 inference for verified originals and explicitly qualified review weights."""
import hashlib
import math
import os
from functools import lru_cache
from pathlib import Path
from threading import RLock

import cv2
import numpy as np

from services.kyeeai_profiles import GRAPHS, REVIEW_ONLY, SCENES
from services import se5_cascade as cascade

BOAT = "bm-boat"
HATCH = "bm-boat-hatch"
NET = "bm-boat-safety-net"
JACKET = "bm-boat-life-jacket"
PPE = "bm-minor-protective"
BRIDGE = "bm-boat-bridge"
PEOPLE = "bm-people"

# Class order from the SDK's decoder tables. Repeated labels are intentional:
# jacket variants and both UAV car channels share a name. Preserve the numeric IDs.
LABELS = {
    BOAT: ("船舶", "船舶·通道1", "船舶·通道2", "船舶·通道3"),
    HATCH: ("舱门关闭", "舱门开启"),
    NET: ("安全网", "舷梯"),
    JACKET: ("救生衣",) * 6,
    PPE: ("手", "头部", "后脑", "绝缘手套", "手套", "安全鞋", "靴子", "拖鞋",
          "其他鞋", "安全帽", "护目镜", "防毒面具", "未戴防毒面具", "RECCO"),
    "bm-fire-big": ("火焰", "烟雾"),
    "bm-hotwork": ("动火作业", "火焰", "烟雾"),
    "bm-swimming": ("游泳", "辅助通道"),
    "bm-fishing": ("人员", "垂钓", "鱼竿"),
    "bm-uav-people-vehicle": ("人员", "小汽车", "小汽车", "公交车", "卡车", "摩托车", "油罐车", "水泥泵车"),
}
LABELS.update({key: scene.labels for key, scene in SCENES.items()})
# Apply the SDK's output masks after argmax. Suppressing logits first would
# turn an unrelated head or bicycle into a lower-scoring electric bike.
TARGETS = {NET: (0,), "bm-hotwork": (0,), "bm-swimming": (0,), "bm-fishing": (1,)}
TARGETS.update({"bm-ebike": (0,), "bm-corridor-heap": (0,)})
TARGETS[cascade.CLASSROOM] = (1,)
DIGESTS = {v[0]: sha for sha, v in GRAPHS.items()}
DIGESTS[BRIDGE] = "7af26ed6f7d70302b5585c584ae635fdf797cb9caa8ca79c48a1d091260fe6f9"
ROOT = Path(__file__).resolve().parents[1]
AUX = {k: ROOT / "uploads" / "models" / k / (k + ".onnx")
       for k in (BOAT, PEOPLE, cascade.HEAD, cascade.HAND, cascade.LID,
                 cascade.VEHICLE, cascade.INSULATOR)}
AUX[BRIDGE] = ROOT / "runtime" / "se5" / (BRIDGE + ".onnx")
_LOCK = RLock()


@lru_cache(48)
def _digest(path, stamp):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def verified(path, key):
    if key not in DIGESTS or Path(path).suffix.lower() != ".onnx":
        return False
    try:
        st = os.stat(path)
        return _digest(str(path), (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)) == DIGESTS[key]
    except OSError:
        return False


@lru_cache(13)
def _load(path, digest):
    import onnxruntime as ort
    # Never deserialize an unverified replacement in the auxiliary path.
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("SE5 权重发生变化，请重新核对模型")
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 2
    providers = ["CPUExecutionProvider"]
    if "CUDAExecutionProvider" in ort.get_available_providers() and os.getenv("YOLO_INFER_BACKEND", "auto").lower() in ("auto", "cuda"):
        # Preload CUDA libraries bundled with the platform's PyTorch installation.
        try:
            import torch  # noqa: F401
        except ImportError:
            pass
        providers.insert(0, ("CUDAExecutionProvider", {"use_tf32": "0"}))
    return ort.InferenceSession(data, opt, providers=providers)


def _session(path, key):
    with _LOCK:
        return _load(str(path), DIGESTS[key])


def _prepare(image, width, height):
    # The adapted graphs expose RGB NCHW even for the UAV plugin. Scale once,
    # no per-channel normalization. Keep exact left/top padding for projection.
    h, w = image.shape[:2]
    ratio = min(width / w, height / h)
    rw, rh = max(1, round(w * ratio)), max(1, round(h * ratio))
    left, top = (width - rw) // 2, (height - rh) // 2
    resized = cv2.resize(image, (rw, rh)) if (rw, rh) != (w, h) else image
    # Write the RGB planes directly into the final allocation, including for non-contiguous ROIs.
    tensor = np.empty((1, 3, height, width), dtype=np.float32)
    if rw != width or rh != height:
        tensor.fill(114)
    tensor[0, :, top:top+rh, left:left+rw] = resized[:, :, ::-1].transpose(2, 0, 1)
    tensor /= 255
    return tensor, (rw / w, rh / h), left, top


def _nms(rows, iou, limit, *, shared=False):
    if not rows:
        return []
    # NMS within each class; use a shared group for competing open/closed states.
    groups = {}
    for row in rows:
        groups.setdefault(0 if shared else row["classId"], []).append(row)
    out = []
    for group in groups.values():
        rects = [[x, y, r-x, b-y] for x, y, r, b in (d["bbox"] for d in group)]
        keep = cv2.dnn.NMSBoxes(rects, [d["confidence"] for d in group], 0.0, iou, top_k=3000)
        out.extend(group[int(i)] for i in np.asarray(keep).reshape(-1))
    return sorted(out, key=lambda d: -d["confidence"])[:limit]


def _predict(session, img, conf, iou, allow=None, limit=300, *, input_name="images"):
    _, _, height, width = session.get_inputs()[0].shape
    tensor, scales, left, top = _prepare(img, width, height)
    pred = session.run(None, {input_name: tensor})[0][0].T
    if not np.isfinite(pred).all():
        raise ValueError("SE5 模型返回了非有限数值")
    # Class channels are contiguous. Skip decoding anchors below the requested threshold.
    scores = pred[:, 4:].max(axis=1)
    pick = scores >= max(conf, 1e-6)
    if not pick.any():
        return []
    pred, scores = pred[pick], scores[pick]
    ids = pred[:, 4:].argmax(axis=1)
    if allow is not None:
        keep = np.isin(ids, allow)
        pred, ids, scores = pred[keep], ids[keep], scores[keep]
    centers = pred[:, :2] - [left, top]
    offsets = pred[:, 2:4] / 2
    boxes = np.column_stack((centers-offsets, centers+offsets)) / (*scales, *scales)
    h, w = img.shape[:2]
    boxes = boxes.clip(0, [w, h, w, h])
    rows = [dict(classId=int(i), confidence=float(c), bbox=b.tolist())
            for b, i, c in zip(boxes, ids, scores) if b[2] > b[0] and b[3] > b[1]]
    return _nms(rows, iou, limit)


def _window(box, shape, margin):
    h, w = shape[:2]
    x, y, r, b = box
    dx, dy = (r-x)*margin, (b-y)*margin
    return max(0, int(x-dx)), max(0, int(y-dy)), min(w, math.ceil(r+dx)), min(h, math.ceil(b+dy))


def _project(rows, region, stage):
    x, y, _, _ = region
    for row in rows:
        l, t, r, b = row["bbox"]
        row.update(bbox=[l+x, t+y, r+x, b+y], stage=stage, cropBox=list(region))
    return rows


def _local(run, image, parents, model, stage, margin, limit):
    out = []
    for parent in parents[:limit]:
        region = _window(parent["bbox"], image.shape, margin)
        l, t, r, b = region
        if min(r-l, b-t) < 16:
            continue
        out.extend(_project(run(model, image[t:b, l:r]), region, stage))
    return out


def _related(a, b, minimum=.5):
    l, t, r, d = a
    x, y, u, v = b
    area = max(0, min(r,u)-max(l,x))*max(0, min(d,v)-max(t,y))
    return area >= minimum * max(1, min((r-l)*(d-t), (u-x)*(v-y)))


def _cascade(key, image, run, iou):
    """Spatial evidence only. A missed child never constitutes a violation."""
    if key in cascade.WORKFLOWS:
        return cascade.cascade(key, image, run, iou)
    info = dict(regions=0, workflow="整图检测")
    if key == NET:
        # Original minor model expects a gangway crop, not an arbitrary boat.
        boats = run(BOAT, image)
        bridges = run(BRIDGE, image)
        bridges += _local(run, image, boats, BRIDGE, "船舶", .08, 3)
        # Close views can exclude the hull. In that case two independent heads
        # must agree on a gangway before a net crop is admissible.
        context = run(NET, image, context=True) if bridges else []
        supported = []
        for b in _nms(bridges, .45, 12):
            hull = any(_related(b["bbox"], _window(p["bbox"], image.shape, .1)) for p in boats)
            # Weak proposals may refine a crop, but two weak scores alone are insufficient.
            confirmed = any(max(b["confidence"], c["confidence"]) >= .35
                            and _related(b["bbox"], c["bbox"], .30) for c in context)
            if confirmed or (hull and b["confidence"] >= .65):
                supported.append(dict(b, evidence="双模型舷梯复核" if confirmed else "高分舷梯与船体关联"))
        bridges = supported[:6]
        hits = _local(run, image, bridges, key, "舷梯", .10, 6)
        info.update(workflow="船舶与全景定位舷梯 → 安全网", boats=len(boats), regions=len(bridges),
                    review=("缺少船体关联或舷梯佐证" if not bridges
                            else "未确认安全网" if not hits else "安全网候选，需复核"),
                    gangways=[dict(bbox=b["bbox"], evidence=b["evidence"], confidence=round(b["confidence"], 4)) for b in bridges])
        return _nms(hits, iou, 100), info
    if key in (JACKET, PPE):
        parents = run(PEOPLE, image)
        local = _local(run, image, parents, key, "人员", .05, 12)
        info.update(workflow="人员定位 → 装备检测", regions=min(12, len(parents)), truncated=len(parents)>12)
        if not parents:
            info.update(workflow="人员未检出，整图复核")
            return run(key, image), info
        # Preserve large foreground subjects and people beyond the crop budget.
        whole = run(key, image)
        for row in whole:
            if not any(_related(row["bbox"], p["bbox"]) for p in parents):
                continue
            if not any(d["classId"] == row["classId"] and _related(row["bbox"], d["bbox"]) for d in local):
                local.append(row)
        return _nms(local, iou, 300, shared=key == JACKET), info
    whole = run(key, image)
    if key == HATCH:
        # The independent hatch method has mutually exclusive open/closed states.
        info.update(workflow="整图舱门检测，开关状态互斥")
        whole = _nms(whole, iou, 300, shared=True)
    return whole, info


# This single-class native model has a separate decoder from the SE5 graphs.
# Only the exact evaluated artifact may use the industrial review profile.
_COAL_V6 = "9d074fa997d9abd92caf51945ebdee14bd710523fff844f3b493dcf7461ff494"


def detector(path, key):
    if key == cascade.COAL and Path(path).suffix.lower() == ".pt":
        st = os.stat(path)
        stamp = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if _digest(str(path), stamp) != _COAL_V6:
            raise ValueError("煤流复核权重校验不通过，请核对模型版本")
        return _CoalReview(str(path))
    if key == "bm-coal-other-v1" and verified(path, cascade.COAL):
        key = cascade.COAL
    if key not in LABELS or not verified(path, key):
        return None
    return Detector(path, key)


@lru_cache(1)
def _coal_model(path):
    from ultralytics import YOLO
    return YOLO(path, task="detect")


class _CoalReview:
    """Retain full-frame localizations. Only corroborated boxes enter replay."""

    def __init__(self, path):
        self.path = path

    def _run(self, image, threshold, nms):
        from inference import _yolo_predict_kwargs
        from industrial.evaluate import visible_predictions
        kwargs = _yolo_predict_kwargs(conf=max(threshold, .001), imgsz=640,
                                      iou=nms, rect=False, max_det=300)
        with _LOCK:
            result = _coal_model(self.path).predict(image, **kwargs)[0]
            return list(visible_predictions(result.boxes.data.tolist())), str(result.boxes.data.device)

    def predict(self, img, conf, iou=None):
        key = cascade.COAL
        threshold, nms = float(conf), .4 if iou is None else float(iou)
        if not (0 <= threshold <= 1 and 0 <= nms <= 1):
            raise ValueError("置信度和 NMS 阈值必须在 0 到 1 之间")
        rows, device = self._run(img, threshold, nms)
        floor, duration, interval = cascade.PREVIEWS[key]
        mirrors = []
        if any(row["confidence"] >= floor for row in rows):
            flipped, _ = self._run(cv2.flip(img, 1), max(threshold, floor), nms)
            w = img.shape[1]
            for item in flipped:
                x, y, r, b = item["bbox"]
                mirrors.append([w-r, y, w-x, b])
        for row in sorted(rows, key=lambda d: d["confidence"], reverse=True):
            matched = False
            if mirrors and row["confidence"] >= floor:
                score, idx = max((cascade.overlap(row["bbox"], box), j)
                                 for j, box in enumerate(mirrors))
                if score >= .5:
                    mirrors.pop(idx)
                    matched = True
            row.update(classId=0, className=LABELS[key][0], rawClassName="coal_other_0",
                       se5Model=key, stage="整图与镜像一致" if matched else "整图",
                       viewCount=2 if matched else 1, replayEligible=matched,
                       reviewOnly=True, alarmEligible=False)
        return rows, dict(workflow="煤流整图定位 → 镜像复核", confidence=threshold,
                          provider=device, nms=nms, rawCount=len(rows), reviewOnly=True,
                          durationSec=duration, intervalSec=interval, alarmFloors=[None],
                          review="仅供煤流异物定位和回放复核，不触发正式告警")


def _uniform_frame(image):
    # Cheap rejection on real video. Only an exact full-frame match can skip detection.
    h, w = image.shape[:2]
    sample = image[::max(1, h//8), ::max(1, w//8)]
    if np.any(sample != image[0, 0]):
        return False
    return not np.any(image != image[0, 0])


class Detector:
    def __init__(self, path, key):
        self.key = key
        self.session = _session(path, key)

    def predict(self, img, conf, iou=None):
        key = self.key
        threshold = float(conf)
        overlap = float(iou) if iou is not None else (.35 if key in (JACKET, PPE, NET, "bm-fire-big") else .4)
        if not (0 <= threshold <= 1 and 0 <= overlap <= 1):
            raise ValueError("置信度和 NMS 阈值必须在 0 到 1 之间")
        missing = set()

        def run(model, frame, *, context=False):
            if context:
                return _predict(self.session, frame, .25, .35, (1,), 12)
            if model == key:
                return _predict(self.session, frame, threshold, overlap, TARGETS.get(key))
            path = AUX[model]
            if not verified(path, model):
                if key == NET or key in cascade.WORKFLOWS:
                    raise RuntimeError(f"前置模型 {model} 缺失或校验失败")
                missing.add(model)
                return []
            return _predict(_session(path, model), frame, .30 if model == BRIDGE else .4, .45,
                            None if model in (BOAT, cascade.LID, cascade.VEHICLE) else (0,), 32)

        if key == NET and not verified(AUX[BRIDGE], BRIDGE):
            raise RuntimeError("舷梯定位权重缺失或校验失败")
        if _uniform_frame(img):
            rows, info = [], dict(workflow="画面检查", regions=0, review="画面为纯色，无法判断目标是否存在")
        else:
            rows, info = _cascade(key, img, run, overlap)
        if missing:
            info["missing"] = sorted(missing)
            info["review"] = "辅助模型不可用，仅执行整图检测"
        if key == "bm-hotwork" and any(d["confidence"] < .35 for d in rows):
            info["review"] = "存在低于 35% 的动火候选，请人工复核"
        info.update(confidence=threshold, nms=overlap, provider=self.session.get_providers()[0])
        scene = SCENES.get(key)
        if key in REVIEW_ONLY:
            info.update(reviewOnly=True)
            info.setdefault("review", "测试版，仅供定位和回放复核，不触发正式告警")
        if scene:
            info.update(alarmFloors=list(scene.floors), durationSec=scene.duration,
                        intervalSec=scene.interval)
        for d in rows:
            i = d["classId"]
            if scene:
                d["se5Model"] = key
                if key in REVIEW_ONLY:
                    d["reviewOnly"] = True
                floor = scene.floors[i]
                d["alarmEligible"] = d.get("alarmEligible", True) and floor is not None and d["confidence"] >= floor
            d.update(className=LABELS[key][i], rawClassName=key[3:].replace("-", "_")+"_"+str(i),
                     confidence=round(d["confidence"], 4), bbox=[round(v, 1) for v in d["bbox"]])
            d.setdefault("stage", "整图")
        return rows, info


@lru_cache(16)
def _font(size):
    from PIL import ImageFont
    for path in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                 "/System/Library/Fonts/PingFang.ttc", "msyh.ttc"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return None


def draw(img, rows, thickness=None):
    from PIL import Image, ImageDraw
    if not rows:
        return img.copy()
    canvas = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    pen = ImageDraw.Draw(canvas)
    w, h = canvas.size
    font = _font(max(14, min(48, round(w / 58))))
    occupied = []
    labels = []
    for d in rows:
        x, y, r, b = map(round, d["bbox"][:4])
        color = "#c63332" if d.get("alerted") else "#0067b3"
        pen.rectangle((x, y, r, b), outline=color, width=thickness or max(2, round(w/450)))
        name = d["className"] if font else d.get("rawClassName", "object")
        tid = d.get("trackId", d.get("localTrackId"))
        label = (f"#{tid} " if tid is not None else "") + f"{name} {d['confidence']:.1%}"
        l, t, u, v = pen.textbbox((0, 0), label, font=font)
        tw, th = u-l+10, v-t+8
        options = [(max(0, min(w-tw, a)), max(0, min(h-th, c)))
                   for c in (y-th, y, b, b-th) for a in (x, r-tw)]
        for a, c in options:
            rect = (a, c, a+tw, c+th)
            if not any(_related(rect, prev, .01) for prev in occupied):
                break
        else:
            # Keep the box visible when no label fits in a crowded scene.
            continue
        occupied.append(rect)
        labels.append((rect, (a+5-l, c+4-t), label, color))
    for rect, pos, label, color in labels:
        pen.rectangle(rect, fill=color)
        pen.text(pos, label, fill="white", font=font)
    return cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)


def predict_review(detector, image, conf, iou=None):
    """Only offline tests may request the additional localization pass."""
    rows, info = detector.predict(image, conf, iou)
    if (not rows and isinstance(detector, Detector)
            and detector.key in (cascade.SLUDGE, cascade.LEVEL, cascade.SPACER)
            and min(image.shape[:2]) >= 48 and not _uniform_frame(image)):
        from services.industrial_review import supplement
        rows = supplement(detector, image, float(conf), info)
    return rows, info
