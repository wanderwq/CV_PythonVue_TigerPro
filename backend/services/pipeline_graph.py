"""One tick uses one source frame. No result from an earlier tick enters a join."""

import math
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass, field

import cv2
import numpy as np

from services import eva_geometry, eva_io, eva_review
from services.eva_catalog import CATALOG, MODELS, REMOTE
from services.eva_operations import (
    LINE_OPS,
    REGION_OPS,
    TRACK_OPS,
    transform,
    validate_params,
)

# Metadata is also the editor's parameter contract.
PLUGINS = {
    "logic.roi": (
        "区域过滤",
        "保留监测区域内的目标，按框内覆盖率判断",
        {"coverage": ["最低覆盖率", 0.5, 0, 1]},
    ),
    "logic.crop": (
        "按目标裁剪",
        "逐框截取子图，保留父目标与原图坐标",
        {"padding": ["外扩比例", 0.1, 0, 1], "limit": ["最多裁剪数", 8, 1, 32]},
    ),
    "logic.region_crop": ("区域裁剪", "按固定多边形裁剪并遮蔽区域外像素", {}),
    "logic.resize": ("图像缩放", "按最长边等比缩放，推理后映射回原图", {"size": ["最长边", 960, 64, 4096]}),
    "logic.confidence": ("置信度过滤", "丢弃低于设定分数的框", {"threshold": ["最低置信度", 0.5, 0, 1]}),
    "logic.classes": ("类别过滤", "使用逗号分隔的类别名或类别编号", {}),
    "logic.enable": ("条件使能", "满足最少目标数时放行下游", {"minimum": ["最少目标数", 1, 1, 10000]}),
    "logic.temporal": (
        "时序统计",
        "最近 N 帧中至少 K 帧有目标时放行",
        {"window": ["帧窗口", 5, 1, 120], "hits": ["至少命中帧", 3, 1, 120]},
    ),
    "logic.count": ("区域目标计数", "统计区域内的当前目标，可连接告警规则", {}),
    "logic.cross": ("越界计数", "按跟踪 ID 统计穿越有向线段的次数", {}),
    "logic.join": ("条件合并", "按整帧或同一目标合并多个分支的判定", {}),
    "logic.result": ("结果生成", "输出可查询的结构化 JSON 与节点耗时", {}),
}
REGIONS = {"logic.roi", "logic.region_crop", "logic.count"}
# Avoid concurrent prediction on a cached mutable model object.
_locks = [threading.Lock() for _ in range(127)]


def check_graph(nodes, edges, order):
    parents = {key: [] for key in nodes}
    levels = {}
    kinds = {}
    spatial = {}
    has_boxes = set()
    tracked = set()
    for a, b in edges:
        if a in parents[b]:
            raise ValueError(f"重复连线 {a} → {b}")
        parents[b].append(a)
    outbound = {n: [] for n in nodes}
    for a, b in edges:
        outbound[a].append(b)
    for key in order:
        item = nodes[key]
        kind, cfg, upstream = item["type"], item["config"], parents[key]
        levels[key] = max((levels[n] + 1 for n in upstream), default=0)
        kinds[key] = kind
        validate_params(kind, cfg)
        spatial[key] = eva_geometry.check_order(kind, cfg, upstream, kinds, spatial, MODELS)
        if kind in eva_review.PORTS:
            eva_review.validate(kind, cfg, upstream and all(n in has_boxes for n in upstream))
        if kind.startswith("detect.") or (
            kind not in ("logic.result", "output.image") and any(n in has_boxes for n in upstream)
        ):
            has_boxes.add(key)
        if kind in TRACK_OPS and not any(n in tracked for n in upstream):
            raise ValueError(f"{key} 需要上游目标跟踪")
        if kind == "track.bytetrack" or (kind not in MODELS and any(n in tracked for n in upstream)):
            tracked.add(key)
        if kind in ("sink.http", "sink.zmq") and (
            not any(kinds[n] == "logic.result" for n in upstream)
            or any(kinds[n] not in ("logic.result", "output.image") for n in upstream)
        ):
            raise ValueError("网络上报需要结果生成组件，图像生成可选")
        if any(kinds[n] == "output.image" for n in upstream) and kind not in (
            "sink.http",
            "sink.zmq",
            "sink.preview",
            "sink.video",
        ):
            raise ValueError("已编码图像需连接上报、预览或视频输出")

        if (
            not outbound[key]
            and not kind.startswith("sink.")
            and kind not in ("logic.result", "output.image")
        ):
            raise ValueError(f"{key} 未连接输出")
        if kind.startswith("source.") or kind == "composite.mtmc":
            if upstream:
                raise ValueError(f"{key} 输入源不能有上游")
            continue
        if not upstream:
            raise ValueError(f"节点 {key} 未连接输入")
        if kind == "logic.cross" and not all(kinds[n] == "track.bytetrack" for n in upstream):
            raise ValueError("越界计数需要连接目标跟踪节点")
        if kind in (
            "logic.roi",
            "logic.crop",
            "logic.count",
            "logic.classes",
            "logic.confidence",
            "track.bytetrack",
            "logic.join",
        ) and any(kinds[n].startswith("source.") for n in upstream):
            raise ValueError(f"{key} 需要目标检测结果")
        if kind == "logic.join" and len(upstream) < 2:
            raise ValueError(f"{key} 合并至少需要两个分支")
        for p in upstream:
            src = kinds[p]
            if src.startswith("sink."):
                raise ValueError(f"{p} 是输出节点，不能继续连线")
            if kind in ("sink.db", "sink.webhook", "sink.mqtt", "logic.vlm_gate") and src not in (
                "logic.alert",
                "logic.vlm_gate",
                "composite.mtmc",
            ):
                raise ValueError(f"{key} 需要告警事件输入")
            if src == "logic.vlm_gate" and not kind.startswith("sink."):
                raise ValueError("视觉复核仅输出事件")
            if (
                src in ("logic.crop", "logic.resize", "logic.region_crop")
                and kind not in eva_geometry.ROTATIONS
                and kind not in MODELS
                and kind
                not in (
                    "detect.ocr",
                    "logic.resize",
                )
            ):
                raise ValueError(f"{p} 输出图像，需连接推理节点")
        if kind == "logic.alert" and cfg.get("region"):
            if not isinstance(cfg["region"], list) or len(cfg["region"]) < 3:
                raise ValueError("无效的监测区")
        camera_roi = kind in MODELS and "cameraRegion" in cfg
        polygon = kind in REGIONS | REGION_OPS or camera_roi
        if (polygon or kind in LINE_OPS | {"logic.cross"}) and not (
            kind == "logic.roi" and not cfg.get("region")
        ):
            pts = cfg.get("cameraRegion" if camera_roi else ("region" if polygon else "line")) or []
            if (
                not isinstance(pts, list)
                or (len(pts) < 3 if polygon else len(pts) != 2)
                or any(
                    not isinstance(p, (list, tuple))
                    or len(p) != 2
                    or any(not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in p)
                    for p in pts
                )
            ):
                raise ValueError(f"{key} 请绘制有效的归一化区域或线段")
            if polygon and cv2.contourArea(np.float32(pts)) <= 0:
                raise ValueError("监测区面积须大于零")
        if kind == "logic.join" and cfg.get("scope", "target") not in ("target", "frame"):
            raise ValueError("请选择整帧或同一目标")
        if kind == "logic.classes" and not cfg.get("classes"):
            raise ValueError("请选择过滤类别")
        if kind == "logic.join" and cfg.get("mode", "and") not in ("and", "or"):
            raise ValueError("合并方式应为 AND 或 OR")
        if kind == "logic.temporal" and cfg.get("hits", 3) > cfg.get("window", 5):
            raise ValueError("命中帧数不能大于帧窗口")
        fields = PLUGINS.get(kind, (None, None, {}))[2]
        if kind == "detect.yolo":
            fields = {"conf": ["置信度", 0.35, 0, 1], "sampleFps": ["推理帧率", 4, 0.5, 15]}
        for k, (label, default, lo, hi) in fields.items():
            v = cfg.get(k, default)
            if (
                not isinstance(v, (float, int))
                or not lo <= v <= hi
                or (k in ("window", "hits", "limit", "size") and int(v) != v)
            ):
                raise ValueError(f"{key} {label} 应在 {lo} 到 {hi} 之间")
    return parents, [[n for n in order if levels[n] == d] for d in range(max(levels.values()) + 1)]


@dataclass
class Packet:
    boxes: list = field(default_factory=list)
    # Encoded image, x, y, horizontal/vertical scale back to original, parent
    crops: list | None = None
    events: list = field(default_factory=list)
    ready: bool = True
    targets: dict = field(default_factory=dict)
    cropped: bool = False
    frame: object = None
    report: list | None = None
    image: bytes | None = None
    empty_event: bool = False
    belt: object = None
    view: eva_geometry.View | None = None
    measured: list | None = None


def merged(packets):
    active = [p for p in packets if p.ready]
    return Packet(
        [dict(b) for p in active for b in p.boxes],
        [c for p in active for c in p.crops or []] if any(p.crops is not None for p in active) else None,
        [e for p in active for e in p.events],
        bool(active),
        {k: v for p in active for k, v in p.targets.items()},
        any(p.cropped for p in active),
        next((p.frame for p in active if p.frame is not None), None),
        next((p.report for p in active if p.report is not None), None),
        next((p.image for p in active if p.image is not None), None),
        any(p.empty_event for p in active),
        belt=active[0].belt if len(packets) == 1 and active else None,
        view=active[0].view if len(packets) == 1 and active else None,
    )


def overlap(a, b):
    x, y, r, t = a
    u, v, m, n = b
    return max(0, min(r, m) - max(x, u)) * max(0, min(t, n) - max(y, v)) / max(1, (r - x) * (t - y))


def join(parts, mode, scope="target"):
    if mode == "and" and not all(p.ready for p in parts):
        return Packet(ready=False)
    if scope == "frame":
        if mode == "and" and any(not p.boxes for p in parts):
            return Packet()
        return merged(parts)
    # A crop detection carries its parent's identity. A full-frame detection
    # may match only one parent, even when ships overlap.
    anchors = {b["parentId"]: b["parentBox"] for p in parts for b in p.boxes if "parentId" in b}
    for p in parts:
        for key, box in getattr(p, "targets", {}).items():
            anchors[key] = box
    groups = {}
    if any(p.cropped for p in parts) and not anchors:
        return Packet()
    for i, p in enumerate(parts):
        for b in p.boxes:
            target = b.get("parentId")
            if target is None and anchors:
                target = max(anchors, key=lambda k: overlap(b["bbox"], anchors[k]))
                if overlap(b["bbox"], anchors[target]) < 0.5:
                    continue
            if target is None:
                match = next(
                    (
                        k
                        for k, (_, sample) in groups.items()
                        if overlap(b["bbox"], sample["bbox"]) >= 0.5
                        and overlap(sample["bbox"], b["bbox"]) >= 0.5
                    ),
                    None,
                )
                target = match or f"box-{len(groups)}"
            present, best = groups.get(target, (set(), b))
            present.add(i)
            groups[target] = (present, max(best, b, key=lambda d: d.get("confidence", 0)))
    return Packet(
        [
            dict(b, matchedTarget=k)
            for k, (ids, b) in groups.items()
            if mode == "or" or len(ids) == len(parts)
        ],
        ready=any(p.ready for p in parts),
    )


def encode(img):
    ok, buf = cv2.imencode(".jpg", img)
    if not ok:
        raise ValueError("图像编码失败")
    return buf.tobytes()


def postprocess(kind, cfg, p, img, state, info):
    h, w = img.shape[:2]
    if kind == "logic.roi" and not cfg.get("region"):
        return p
    if kind in REGIONS or kind == "logic.cross":
        pts = np.int32(np.array(cfg["line" if kind == "logic.cross" else "region"]) * [w, h])
    if kind in REGIONS:
        mask = cv2.fillPoly(np.zeros((h, w), np.uint8), [pts], 1)
        if kind == "logic.region_crop":
            x, y, r, t = cv2.boundingRect(pts)
            cut = cv2.bitwise_and(img, img, mask=mask)[y : y + t, x : x + r]
            p.crops = [(encode(cut), x, y, 1, 1, None)]
        else:
            roi_area = int(mask.sum())

            def inside(b):
                x, y, r, t = map(int, b["bbox"][:4])
                a = mask[max(y, 0) : min(h, t), max(x, 0) : min(w, r)]
                if cfg.get("measure") == "IoU":
                    intersection = int(a.sum())
                    return intersection / max(1, roi_area + a.size - intersection) >= cfg.get("coverage", 0.5)
                return a.size and a.mean() >= cfg.get("coverage", 0.5)

            p.boxes = list(filter(inside, p.boxes))
            info["count"] = len(p.boxes)
    elif kind == "logic.crop":
        p.cropped = True
        p.crops = []
        for b in p.boxes[: int(cfg.get("limit", 8))]:
            x, y, r, t = b["bbox"][:4]
            pad = cfg.get("padding", 0.1)
            dx, dy = (r - x) * pad, (t - y) * pad
            x, y, r, t = (
                max(0, int(x - dx)),
                max(0, int(y - dy)),
                min(w, math.ceil(r + dx)),
                min(h, math.ceil(t + dy)),
            )
            if r > x and t > y:
                p.crops.append((encode(img[y:t, x:r]), x, y, 1, 1, b))
    elif kind == "logic.resize":
        out = []
        for data, x, y, sx, sy, parent in p.crops if p.crops is not None else [(None, 0, 0, 1, 1, None)]:
            a = cv2.imdecode(np.frombuffer(data, np.uint8), 1) if data else img
            ah, aw = a.shape[:2]
            f = cfg.get("size", 960) / max(ah, aw)
            b = cv2.resize(a, (max(1, round(aw * f)), max(1, round(ah * f))))
            out.append((encode(b), x, y, sx * aw / b.shape[1], sy * ah / b.shape[0], parent))
        p.crops = out
    elif kind == "logic.confidence":
        p.boxes = [b for b in p.boxes if b.get("confidence", 0) >= cfg.get("threshold", 0.5)]
    elif kind == "logic.classes":
        wanted = {str(s).strip() for s in cfg["classes"]}
        p.boxes = [b for b in p.boxes if str(b.get("classId")) in wanted or b.get("className") in wanted
                   or b.get("rawClassName") in wanted]
    elif kind == "logic.enable":
        labels = {s.strip() for s in cfg.get("labels", "").split(",") if s.strip()}
        p.ready = sum(
            not labels or b.get("className") in labels or b.get("rawClassName") in labels
            or str(b.get("classId")) in labels for b in p.boxes
        ) >= cfg.get("minimum", 1)
    elif kind == "logic.temporal":
        history = state.setdefault("history", deque(maxlen=int(cfg.get("window", 5))))
        history.append(bool(p.boxes))
        if sum(history) < cfg.get("hits", 3):
            p.boxes = []
    elif kind == "logic.cross":
        a, b = pts.astype(float)

        def side(u, v, t):
            return (v[0] - u[0]) * (t[1] - u[1]) - (v[1] - u[1]) * (t[0] - u[0])

        now = {}
        for det in p.boxes:
            tid = det.get("trackId")
            if tid is None:
                continue
            x, y, r, t = det["bbox"][:4]
            c = now[tid] = ((x + r) / 2, (y + t) / 2)
            prev = state.get("last", {}).get(tid)
            if (
                prev
                and side(a, b, c) * side(a, b, prev) <= 0
                and side(a, b, prev) != 0
                and side(prev, c, a) * side(prev, c, b) <= 0
            ):
                state["count"] = state.get("count", 0) + 1
        state["last"] = now
        info["crossings"] = state.get("count", 0)
    return p


class Graph:
    def __init__(self, norm, models):
        self.norm = norm
        self.models = models
        self.state = defaultdict(dict)
        self.pool = ThreadPoolExecutor(max_workers=max(1, min(4, len(models))), thread_name_prefix="eva")
        self.metrics = {}
        self.pending = {}
        # Low-score candidates can recover a track but must never enter another output branch.
        from services.mtmc_local_track import ASSOCIATION_CONF, bytetrack_available

        self.thresholds = {}
        for key in models:
            threshold = norm["nodes"][key]["config"].get("conf", 0.35)
            children = norm["outAdj"][key]
            if (
                children
                and all(norm["nodes"][n]["type"] == "track.bytetrack" for n in children)
                and bytetrack_available()
            ):
                threshold = min(threshold, ASSOCIATION_CONF)
            self.thresholds[key] = threshold
        self.outputs = {}
        self.regions = [n["config"]["region"] for n in norm["nodes"].values() if n["config"].get("region")]

    def close(self):
        for state in self.state.values():
            eva_io.finish(state)
        self.pool.shutdown(wait=True, cancel_futures=True)

    def infer(self, key, p, jpeg, detect):
        cfg = self.norm["nodes"][key]["config"]
        kind = self.norm["nodes"][key]["type"]
        path, model = self.models.get(key, ("ocr", "ocr"))
        boxes = []
        targets = {}
        crops = p.crops if p.crops is not None else [(jpeg, 0, 0, 1, 1, None)]
        if not cfg.get("autoCrop", True) and p.cropped:
            crops = [(jpeg, 0, 0, 1, 1, None)]
        for data, x, y, sx, sy, parent in eva_io.tiles(crops, cfg):
            if parent:
                targets[parent["detectionId"]] = parent["bbox"]
            with _locks[hash(path) % len(_locks)]:
                detections = eva_io.predict(
                    kind, path, data, cfg, model, detect, self.thresholds.get(key, cfg.get("conf", 0.4))
                )
            for det in detections:
                if (
                    cfg.get("classes")
                    and det.get("className") not in cfg["classes"]
                    and det.get("rawClassName") not in cfg["classes"]
                    and str(det.get("classId")) not in cfg["classes"]
                ):
                    continue
                l, t, r, b = det["bbox"][:4]
                item = dict(
                    det,
                    bbox=[l * sx + x, t * sy + y, r * sx + x, b * sy + y],
                    nodeId=key,
                    modelKey=model,
                    detectionId=f"{key}-{len(boxes)}",
                )
                for field in ("cropBox", "parentBox"):
                    if field in item:
                        cl, ct, cr, cb = item[field]
                        item[field] = [cl * sx + x, ct * sy + y, cr * sx + x, cb * sy + y]
                if "parentBox" in item and item.get("se5Model"):
                    item["associationBox"] = item["parentBox"]
                for attr in ("points", "contour", "obb"):
                    if attr in item:
                        item[attr] = [[pt[0] * sx + x, pt[1] * sy + y, *pt[2:]] for pt in item[attr]]
                if p.view is not None and not eva_geometry.remap(item, p.view):
                    continue
                if parent:
                    item.update(parentId=parent["detectionId"], parentBox=parent["bbox"])
                boxes.append(item)
        if cfg.get("tiled"):
            boxes = eva_io.suppress(boxes, cfg["nms"])
        packet = Packet(boxes, frame=None if p.view is not None else p.frame, belt=p.belt)
        packet.targets = targets
        packet.cropped = bool(targets) or crops == []
        return packet

    def _input(self, packet, parent, key):
        route = self.norm.get("reviewRoutes", {}).get(key, {}).get(parent)
        if route is None or not packet.ready:
            return packet
        field = eva_review.FIELDS[self.norm["nodes"][parent]["type"]]
        # Never forward an unfiltered report, image, or event via a subset port.
        return Packet(
            boxes=[b for b in packet.boxes if b[field]["route"] == route],
            frame=packet.frame,
            belt=packet.belt,
        )

    def tick(self, jpeg, img, now, detect, callback, debug=False):
        result = {}
        metrics = {}
        for level in self.norm["levels"]:
            jobs = {}
            for key in level:
                node = self.norm["nodes"][key]
                kind, cfg = node["type"], node["config"]
                parts = [self._input(result[k], k, key) for k in self.norm["parents"][key]]
                p = merged(parts) if parts else Packet()
                if kind not in ("logic.result", "output.image", "sink.http", "sink.zmq"):
                    p.boxes = [b for b in p.boxes if b.get("change") != "disappear"]
                if kind in ("sink.http", "sink.zmq") and parts:
                    report = next((q for q in parts if q.report is not None), None)
                    if not report or not report.ready:
                        p.ready = False
                    else:
                        p.boxes = list(report.boxes)
                start = time.perf_counter()
                info = metrics[key] = {}
                state = self.state[key]
                if kind == "logic.join":
                    p = join(parts, cfg.get("mode", "and"), cfg.get("scope", "target"))
                elif not p.ready:
                    pass
                elif kind in MODELS or kind == "detect.ocr":
                    if key in self.pending and not self.pending[key].done():
                        raise ValueError(f"检测节点 {key} 上次推理仍未完成")
                    if now - state.get("at", -1e10) + 1e-6 < 1 / cfg.get("sampleFps", 4):
                        p = Packet(ready=False)
                    else:
                        state["at"] = now
                        data = jpeg
                        if p.view is not None:
                            # In-process OpenCV input. Preserve the pixels without PNG compression or JPEG loss.
                            if p.crops is None:
                                data = cv2.imencode(".bmp", p.frame)[1].tobytes()
                        elif p.frame is not None:
                            data = encode(p.frame)
                        self.pending[key] = self.pool.submit(self.infer, key, p, data, detect)
                        jobs[key] = (self.pending[key], start)
                        continue
                else:
                    picture = p.frame if p.frame is not None else img
                    if kind in ("logic.result", "output.image"):
                        eva_io.output(kind, cfg, p, picture, state, now, self.regions, debug)
                    elif kind in eva_geometry.KINDS:
                        p = eva_geometry.apply(kind, cfg, p, picture, info)
                    elif kind in eva_review.PORTS:
                        p = eva_review.apply(kind, cfg, p, info)
                    elif kind in PLUGINS:
                        p = postprocess(kind, cfg, p, picture, state, info)
                    elif (
                        kind in CATALOG
                        and kind not in REMOTE
                        and not kind.startswith("source.")
                        and kind != "track.bytetrack"
                    ):
                        p = transform(kind, cfg, p, picture, state, now, info)
                    else:
                        p = callback(key, kind, p)
                    if kind != "track.bytetrack":
                        for j, b in enumerate(p.boxes):
                            if kind == "logic.split" or "detectionId" not in b:
                                b["detectionId"] = f"{key}-{j}"
                result[key] = p
                info.update(
                    count=len(p.boxes), ready=p.ready, ms=round((time.perf_counter() - start) * 1000, 2)
                )
            for key, (future, start) in jobs.items():
                try:
                    p = result[key] = future.result(timeout=max(0, 30 - (time.perf_counter() - start)))
                except TimeoutError as exc:
                    raise ValueError(f"检测节点 {key} 超时，本帧结果已丢弃") from exc
                region = self.norm["nodes"][key]["config"].get("cameraRegion")
                if region:
                    # Camera coordinates refer to the source frame, even after nested crops.
                    h, w = img.shape[:2]
                    contour = np.float32(region) * np.float32([w, h])

                    def inside(box):
                        x, y, r, b = box["bbox"]
                        return cv2.pointPolygonTest(contour, ((x + r) / 2, (y + b) / 2), False) >= 0

                    p.boxes = list(filter(inside, p.boxes))
                metrics[key].update(
                    count=len(p.boxes), ready=True, ms=round((time.perf_counter() - start) * 1000, 2)
                )
        self.metrics = metrics
        self.outputs = result
        targets = (
            self.norm["overlayIds"]
            or [k for k in self.norm["order"] if self.norm["nodes"][k]["type"] == "logic.result"]
            or self.norm["detectIds"]
            or [self.norm["order"][-1]]
        )
        return merged([result[k] for k in targets]).boxes
