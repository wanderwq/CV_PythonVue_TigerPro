"""Source-space calibration and reversible, branch-local image transforms for EVA."""

import itertools
import math
from dataclasses import dataclass

import cv2
import numpy as np

BELT = "logic.belt"
ROTATE = "logic.rotate"
ORIENT = "logic.orient"
SIZE = "logic.relative_size"
ROTATIONS = {ROTATE, ORIENT}
KINDS = ROTATIONS | {BELT, SIZE}
BEARINGS = {"向右": 0, "向下": 90, "向左": 180, "向上": -90}


def _labels(text):
    return {s.strip() for s in text.replace("，", ",").split(",") if s.strip()}


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def validate_belt(pairs):
    if not isinstance(pairs, list) or not 2 <= len(pairs) <= 16:
        raise ValueError("请沿输送方向标定 2 至 16 对带边")
    for pair in pairs:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(
                not isinstance(p, list)
                or len(p) != 2
                or not all(type(v) in (float, int) and 0 <= v <= 1 for v in p)
                for p in pair
            )
        ):
            raise ValueError("带边坐标应为 0 至 1 的归一化点对")
    # Each section separates all previous stations from all subsequent ones.
    a = np.asarray(pairs, dtype=float)
    sign = 0
    for i, (left, right) in enumerate(a):
        for j, pair in enumerate(a):
            if j == i:
                continue
            for pt in pair:
                side = _cross(right - left, pt - left) * (1 if j > i else -1)
                if abs(side) < 1e-7 or side * sign < 0:
                    raise ValueError("带边重合、交叉或点对顺序不一致，请沿同一方向标定")
                sign = side


def check_order(kind, cfg, parents, upstream, state, models):
    """State follows a single image branch. Never borrow calibration from a sibling."""
    source = parents[0] if len(parents) == 1 else None
    belt, turned, detected = state.get(source, (False, False, False))
    if any(state[k][1] for k in parents) and (
        len(parents) != 1 or kind not in ROTATIONS | models | {"logic.resize", "detect.ocr"}
    ):
        raise ValueError("旋转图像请连接本地推理节点，完成坐标回映后再处理")
    if kind in KINDS and source is None:
        raise ValueError("工业视觉节点需要单路输入")
    if kind == BELT:
        if not upstream[source].startswith("source."):
            raise ValueError("皮带区域标定应接在原图输入之后")
        validate_belt(cfg.get("sections"))
        belt = True
    if kind in ROTATIONS:
        if detected or upstream[source] not in ROTATIONS | {
            BELT,
            "source.image",
            "source.rtsp",
            "logic.resize",
            "logic.region_crop",
            "logic.gray",
        }:
            raise ValueError("请在检测之前旋转整图或区域图")
        if kind == ORIENT and cfg["direction"] == "自动（按标定）" and not belt:
            raise ValueError("自动方向需要上游皮带区域标定，也可手动指定方向")
        turned = True
    if kind in models or kind == "detect.ocr":
        detected, turned = True, False
    if kind in {"logic.undistort", "logic.panorama", "logic.join"}:
        belt = False
    if kind == SIZE:
        if not belt or not detected:
            raise ValueError("相对尺寸需要同一路径上的皮带区域标定和目标检测")
        if _labels(cfg["sizeLabels"]) & _labels(cfg["exemptLabels"]):
            raise ValueError("按比例判断与豁免类别不能重复")
    return belt, turned, detected


@dataclass(frozen=True)
class View:
    inverse: np.ndarray  # Pixel edge coordinates, transformed image -> source
    width: int
    height: int


def _points(points, matrix):
    a = np.asarray(points, dtype=float)
    return a @ matrix[:2, :2].T + matrix[:2, 2]


def _warp(image, angle):
    h, w = image.shape[:2]
    forward = np.eye(3)
    forward[:2] = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    a, b = np.abs(forward[0, :2])
    width, height = math.ceil(w * a + h * b - 1e-8), math.ceil(w * b + h * a - 1e-8)
    if width * height > 40000000 or max(width, height) >= 32767:
        raise ValueError("旋转输出过大，请先缩放")
    forward[:2, 2] += [(width - w) / 2, (height - h) / 2]
    if abs(angle - round(angle / 90) * 90) < 1e-8:
        return np.ascontiguousarray(np.rot90(image, round(angle / 90))), np.rint(forward)
    # warpAffine samples pixel centers; boxes use pixel edges.
    center = forward[:2].copy()
    center[:, 2] += center[:, :2] @ np.array([0.5, 0.5]) - 0.5
    return cv2.warpAffine(image, center, (width, height)), forward


def rotate(packet, img, kind, cfg, info):
    view = packet.view or View(np.eye(3), img.shape[1], img.shape[0])
    back = view.inverse
    if packet.crops is not None:
        if len(packet.crops) != 1 or packet.crops[0][-1] is not None:
            raise ValueError("旋转仅支持整图或单个固定区域")
        data, x, y, sx, sy, _ = packet.crops[0]
        img = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
        back = back @ np.array([[sx, 0, x], [0, sy, y], [0, 0, 1]])
        packet.crops = None
    if kind == ORIENT:
        if cfg["direction"] == "自动（按标定）":
            if packet.belt is None:
                raise ValueError("缺少方向标定")
            axis = packet.belt[-1].mean(axis=0) - packet.belt[0].mean(axis=0)
        else:
            rad = math.radians(BEARINGS.get(cfg["direction"], cfg["bearing"]))
            axis = [math.cos(rad), math.sin(rad)]
        dx, dy = np.linalg.solve(back[:2, :2], axis)
        angle = (math.degrees(math.atan2(dy, dx)) - BEARINGS[cfg["target"]] + 180) % 360 - 180
        info["target"] = cfg["target"]
    else:
        angle = cfg["angle"]
    packet.frame, forward = _warp(img, angle)
    packet.view = View(back @ np.linalg.inv(forward), view.width, view.height)
    info.update(angle=round(angle, 4), width=packet.frame.shape[1], height=packet.frame.shape[0])


def remap(item, view):
    def mapped(points):
        return _points(points, view.inverse).clip([0, 0], [view.width, view.height])

    for field in ("bbox", "cropBox", "parentBox", "associationBox"):
        if field not in item:
            continue
        x, y, r, b = item[field][:4]
        quad = mapped([[x, y], [r, y], [r, b], [x, b]])
        item[field] = [*quad.min(0).tolist(), *quad.max(0).tolist()]
        if field == "bbox":
            item["sourceQuad"] = quad.tolist()
    for field in ("points", "contour", "obb"):
        pts = item.get(field)
        if pts:
            coords = mapped([p[:2] for p in pts])
            item[field] = [[*xy, *p[2:]] for xy, p in zip(coords.tolist(), pts)]
    x, y, r, b = item["bbox"]
    return r > x and b > y


def section_at(belt, center):
    # Solve for the interpolated cross-section through the center, including tapered belts.
    for a, b in itertools.pairwise(belt):

        def side(pair):
            return _cross(pair[1] - pair[0], center - pair[0])

        start = side(a)
        end = side(b)
        if start * end > 1e-6:
            continue
        delta = b - a
        # Parallel cross-sections (even on a tapered belt) have an exact linear solution.
        if abs(_cross(a[1] - a[0], b[1] - b[0])) < 1e-8:
            offset = _cross(a[1] - a[0], delta[0])
            if abs(offset) < 1e-9:
                continue
            t = start / offset
        else:
            lo, hi = 0.0, 1.0
            for _ in range(32):
                t = (lo + hi) / 2
                if side(a + t * delta) * start > 0:
                    lo = t
                else:
                    hi = t
            t = (lo + hi) / 2
        left, right = a + t * delta
        width = float(np.linalg.norm(right - left))
        if width < 1:
            return None
        axis = (right - left) / width
        if -1e-6 <= (center - left) @ axis <= width + 1e-6:
            return left, right, width, axis
    return None


def measure(packet, img, cfg, info):
    if packet.belt is None:
        raise ValueError("缺少同一画面的带边标定")
    sized, exempt = _labels(cfg["sizeLabels"]), _labels(cfg["exemptLabels"])
    h, w = img.shape[:2]
    kept, samples = [], []
    counts = {"passCount": 0, "reviewCount": 0, "belowCount": 0}
    for obj in packet.boxes:
        names = {str(obj[k]) for k in ("className", "classId", "rawClassName") if k in obj}
        x, y, r, b = obj["bbox"][:4]
        section = section_at(packet.belt, np.array([(x + r) / 2, (y + b) / 2]))
        result = {"decision": "待复核", "percent": None, "threshold": cfg["percent"]}
        if section is None:
            result["reason"] = "超出标定范围"
        else:
            left, right, width, axis = section
            corners = obj.get("obb") or obj.get("sourceQuad") or [[x, y], [r, y], [r, b], [x, b]]
            projected = (np.asarray(corners) - left) @ axis
            span = float(np.ptp(projected))
            ratio = 100 * span / width
            result.update(
                percent=round(ratio, 4),
                meetsThreshold=bool(ratio + 1e-6 >= cfg["percent"]),
                widthPx=round(width, 2),
                spanPx=round(span, 2),
                section=[left.tolist(), right.tolist()],
            )
            if names & exempt and not names & sized:
                result.update(decision="通过", reason="豁免尺寸")
            elif not names & sized or names & exempt:
                result["reason"] = "类别未区分或规则冲突"
            elif min(x, y, w - r, h - b) <= 0 or projected.min() < -1e-5 or projected.max() > width + 1e-5:
                result["reason"] = "边缘截断"
            elif cfg["margin"] and abs(ratio - cfg["percent"]) <= cfg["margin"] + 1e-6:
                result["reason"] = "临界尺寸"
            else:
                result["decision"] = "通过" if result["meetsThreshold"] else "低于阈值"
                result["reason"] = "尺寸比较"
        obj["relativeSize"] = result
        counts[
            {"通过": "passCount", "待复核": "reviewCount", "低于阈值": "belowCount"}[result["decision"]]
        ] += 1
        if cfg["policy"] == "仅测量" or result["decision"] == "通过":
            kept.append(obj)
        samples.append(obj)
    packet.boxes = kept
    packet.measured = samples
    info.update(
        **counts,
        threshold=cfg["percent"],
        policy=cfg["policy"],
        measurements=[dict(o["relativeSize"], label=o.get("className", "")) for o in samples[:32]],
    )


def apply(kind, cfg, p, img, info):
    if kind == BELT:
        p.belt = np.asarray(cfg["sections"], dtype=float) * [img.shape[1], img.shape[0]]
        info.update(stations=len(p.belt), widths=[round(float(np.linalg.norm(b - a)), 1) for a, b in p.belt])
    elif kind in ROTATIONS:
        rotate(p, img, kind, cfg, info)
    else:
        measure(p, img, cfg, info)
    return p


def _caption(rect, label, shape, taken):
    """Use a free corner of the box, keeping the caption inside the preview."""
    x, y, r, b = rect
    h, w = shape[:2]
    (tw, th), baseline = cv2.getTextSize(label, 0, 0.5, 1)
    dx, dy = tw + 8, th + baseline + 6
    if dx > w or dy > h:
        return None
    for row in (y - dy, b, y, b - dy, y - 2 * dy, b + dy):
        top = min(max(0, row), h - dy)
        for col in (x, r - dx):
            left = min(max(0, col), w - dx)
            if all(left + dx <= x0 or left >= x1 or top + dy <= y0 or top >= y1 for x0, y0, x1, y1 in taken):
                return left, top, left + dx, top + dy
    return None


def preview(kind, packet, img):
    if kind not in KINDS or not packet.ready:
        return None
    if kind in ROTATIONS:
        return packet.frame
    canvas = img.copy()
    if packet.belt is None:
        return canvas
    edges = np.rint(packet.belt).astype(np.int32)
    for line in edges.transpose(1, 0, 2):
        cv2.polylines(canvas, [line.copy()], False, (240, 210, 20), 2, cv2.LINE_AA)
    if kind == BELT:
        for i, (a, b) in enumerate(edges):
            cv2.line(canvas, a, b, (70, 210, 255), 2)
            cv2.putText(canvas, str(i + 1), tuple((a + b) // 2), 0, 0.65, (0, 255, 255), 2)
        centers = edges.mean(axis=1).astype(np.int32)
        cv2.arrowedLine(canvas, centers[0], centers[-1], (100, 255, 90), 2)
    captions = {}
    for obj in packet.measured or []:
        result = obj["relativeSize"]
        color = {"通过": (90, 240, 60), "低于阈值": (170, 170, 170), "待复核": (30, 170, 255)}[
            result["decision"]
        ]
        x, y, r, b = map(int, obj["bbox"])
        if "section" in result:
            a, z = np.rint(result["section"]).astype(np.int32)
            cv2.line(canvas, a, z, color, 1)
        cv2.rectangle(canvas, (x, y), (r, b), color, 2)
        if len(captions) < 32:
            label = "N/A" if result["percent"] is None else f"{result['percent']:.1f}%"
            rect = _caption((x, y, r, b), label, canvas.shape, captions)
            if rect:
                captions[rect] = label, color
    for (x, y, r, b), (label, color) in captions.items():
        cv2.rectangle(canvas, (x, y), (r - 1, b - 1), (18, 27, 33), -1)
        cv2.putText(canvas, label, (x + 4, b - 8), 0, 0.5, color, 1, cv2.LINE_AA)
    return canvas
