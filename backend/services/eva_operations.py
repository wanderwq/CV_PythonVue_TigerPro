"""Per-node transforms. State belongs to one graph and never to a global camera."""

import ast
import math
import operator
import re
from datetime import datetime
from functools import lru_cache

import cv2
import numpy as np

REGION_OPS = {"logic.zone_enter", "logic.zone_dwell", "logic.cross_time", "logic.gray", "logic.pixels"}
LINE_OPS = {"logic.facing", "logic.direction"}
TRACK_OPS = {
    "logic.dwell",
    "logic.zone_dwell",
    "logic.zone_enter",
    "logic.speed",
    "logic.cross_time",
    "logic.stationary",
    "logic.moving",
    "logic.direction",
    "logic.pass",
    "logic.cycle",
}
MATH = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Gt: operator.gt,
    ast.Lt: operator.lt,
    ast.GtE: operator.ge,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}


@lru_cache(128)
def formula(expr):
    if len(expr) > 256:
        raise ValueError("表达式最多 256 字符")
    try:
        tree = ast.parse(expr, mode="eval").body
    except SyntaxError as exc:
        raise ValueError("表达式语法无效") from exc
    for part in ast.walk(tree):
        if type(part) not in (
            *MATH,
            ast.BinOp,
            ast.UnaryOp,
            ast.BoolOp,
            ast.And,
            ast.Or,
            ast.Compare,
            ast.Name,
            ast.Constant,
            ast.Load,
        ):
            raise ValueError("仅允许数值、字段、四则运算和逻辑比较")
        if isinstance(part, ast.Constant) and type(part.value) not in (int, float, bool):
            raise ValueError("仅支持数值常量")
        if isinstance(part, ast.Name) and not re.fullmatch(r"x|y|w|h|score|count|[xyp]\d{1,3}", part.id):
            raise ValueError("未知表达式变量 " + part.id)
    return tree


def evaluate(t, values):
    if isinstance(t, ast.Name):
        return values[t.id]
    if isinstance(t, ast.Constant):
        return float(t.value)
    if isinstance(t, ast.BoolOp):
        return (all if isinstance(t.op, ast.And) else any)(evaluate(v, values) for v in t.values)
    if isinstance(t, ast.UnaryOp):
        return MATH[type(t.op)](evaluate(t.operand, values))
    if isinstance(t, ast.BinOp):
        v = MATH[type(t.op)](evaluate(t.left, values), evaluate(t.right, values))
        if not math.isfinite(v):
            raise ValueError("表达式结果溢出")
        return v
    value = evaluate(t.left, values)
    for op, right in zip(t.ops, t.comparators):
        other = evaluate(right, values)
        if not MATH[type(op)](value, other):
            return False
        value = other
    return True


def validate_params(kind, c):
    if "expression" in c:
        formula(c["expression"])
    if kind in ("logic.regex", "logic.extract"):
        import regex

        try:
            compiled = regex.compile(c["pattern"])
        except regex.error as exc:
            raise ValueError("正则表达式无效") from exc
        if c.get("index", 0) > compiled.groups:
            raise ValueError("捕获组序号超出范围")
    if kind == "logic.timer":
        for k in ("start", "end"):
            if not re.fullmatch("[0-9]{2}:[0-9]{2}", c[k]):
                raise ValueError("请输入 HH:mm 时间")
            datetime.strptime(c[k], "%H:%M")
    if kind in ("logic.angle", "logic.facing"):
        indices = list(map(int, c["points"].split(",")))
        if len(indices) != (3 if kind == "logic.angle" else 2) or min(indices) < 0:
            raise ValueError("关键点编号无效")
    if kind == "logic.match":
        positions(c["positions"])
    if kind == "logic.undistort":
        nums = list(map(float, c["coeffs"].split(",")))
        if len(nums) != 5 or not all(math.isfinite(v) for v in nums):
            raise ValueError("需要 5 个畸变参数")
    for low, high in [("lower", "upper"), ("minRatio", "maxRatio"), ("minArea", "maxArea")]:
        if low in c and high in c and c[low] > c[high]:
            raise ValueError("上下限顺序无效")


def positions(value):
    points = []
    for line in value.strip().splitlines():
        name, x, y = line.split(",")
        if not name or not (0 <= float(x) <= 1 and 0 <= float(y) <= 1):
            raise ValueError("位置坐标应为 0 到 1")
        points.append((name, float(x), float(y)))
    if not points:
        raise ValueError("未配置位置")
    return points


def bounds(b):
    return b["bbox"][:4]


def center(b):
    x, y, r, t = bounds(b)
    return ((x + r) / 2, (y + t) / 2)


def area(b):
    x, y, r, t = bounds(b)
    return (r - x) * (t - y)


def polygon(b):
    x, y, r, t = bounds(b)
    return np.float32(b.get("obb") or [[x, y], [r, y], [r, t], [x, t]])


def angle(a, b):
    denom = math.hypot(*a) * math.hypot(*b)
    return math.degrees(math.acos(max(-1, min(1, np.dot(a, b) / denom)))) if denom else 361


def box(label, rect, **extra):
    return dict(bbox=list(rect), className=label, confidence=1.0, **extra)


def paint(img, boxes, thickness=2):
    out = img.copy()
    special = []
    for b in boxes:
        if b.get("rawClassName"):
            special.append(b)
            continue
        pts = polygon(b).astype(np.int32)
        if b.get("contour"):
            pts = np.int32(b["contour"])
        cv2.polylines(out, [pts], True, (60, 230, 120), thickness)
        for point in b.get("points", []):
            cv2.circle(out, tuple(map(int, point[:2])), 3, (40, 200, 255), -1)
        cv2.putText(out, str(b.get("className", "")), tuple(pts[0]), 0, 0.55, (60, 230, 120), 1, cv2.LINE_AA)
    if special:
        from services.se5_detection import draw
        return draw(out, special, thickness)
    return out


def read_codes(img, kind, state):
    if kind == "qr":
        if "reader" not in state:
            state["reader"] = cv2.QRCodeDetector()
        ok, values, corners, _ = state["reader"].detectAndDecodeMulti(img)
    else:
        if not hasattr(cv2, "barcode_BarcodeDetector"):
            raise ValueError("OpenCV 需要条码模块")
        if "reader" not in state:
            state["reader"] = cv2.barcode_BarcodeDetector()
        ok, values, _, corners = state["reader"].detectAndDecodeWithType(img)
    if not ok:
        return []
    return [
        box(kind, [*pts.min(0).tolist(), *pts.max(0).tolist()], text=value, obb=pts.tolist())
        for value, pts in zip(values, corners)
        if value
    ]


def diff_image(img, kind, c, state, pts):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    old = state.get("baseline")
    if old is None or old.shape != gray.shape:
        state.clear()
        old = state["baseline"] = gray
    mask = (cv2.absdiff(old, gray) > c["delta"]).astype("uint8")
    if kind == "pixels":
        state["baseline"] = gray
        roi = cv2.fillPoly(np.zeros_like(gray), [pts], 1)
        ratio = float((mask & roi).sum() / max(1, roi.sum()))
        x, y, w, h = cv2.boundingRect(pts)
        return [box(kind, [x, y, x + w, y + h], ratio=ratio)] if ratio >= c["threshold"] else []
    if kind == "change":
        state["hits"] = np.minimum(120, state.get("hits", 0) + mask) * mask
        mask = np.uint8(state["hits"] >= c["hits"])
    else:
        state["baseline"] = gray
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    return [
        box(kind, [x, y, x + w, y + h])
        for x, y, w, h in (cv2.boundingRect(q) for q in contours if cv2.contourArea(q) >= c["area"])
    ][:500]


def panorama(img, c):
    w = c["width"]
    h = w // 2
    f = w / (2 * math.tan(math.radians(c["fov"]) / 2))
    y, x = np.indices((h, w), np.float32)
    x = (x - w / 2) / f
    y = (h / 2 - y) / f
    a = math.radians(c["pitch"])
    z = math.cos(a) - y * math.sin(a)
    lat = np.arctan2(y * math.cos(a) + math.sin(a), np.hypot(x, z))
    lon = np.arctan2(x, z) + math.radians(c["yaw"])
    return cv2.remap(
        img,
        np.float32((lon / (2 * math.pi) + 0.5) * img.shape[1]),
        np.float32((0.5 - lat / math.pi) * (img.shape[0] - 1)),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_WRAP,
    )


def match(b, name):
    return str(b.get("classId")) == name or b.get("className") == name


def track_filter(op, c, boxes, state, now, img, pts, info=None):
    zone = op in ("zone_dwell", "zone_enter")
    observations = []
    if zone and info is not None:
        info["observations"] = observations
    records = state.setdefault("records", {})
    output = []
    shift = (0, 0)
    if op == "moving":
        gray = np.float32(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        if "gray" in state and gray.shape == state["gray"].shape:
            delta, quality = cv2.phaseCorrelate(state["gray"], gray)
            if quality > 0.1:
                shift = delta
        state["gray"] = gray
    for b in boxes:
        tid = b.get("trackId")
        if tid is None:
            continue
        pos = center(b)
        rec = records.setdefault(tid, dict(start=now))
        old = rec.get("pos")
        dt = now - rec.get("at", now)
        if zone and (dt >= 3 or dt < 0):
            rec.clear()
        rec.update(pos=pos, at=now)
        if zone or op in ("cross_time", "dwell"):
            inside = op == "dwell" or cv2.pointPolygonTest(pts, pos, False) >= 0
            if inside:
                rec.setdefault("entry", now)
            duration = round(now - rec.get("entry", now), 3)
            b["seconds"] = duration
            keep = (
                (inside and duration >= c.get("seconds", 0))
                if op != "cross_time"
                else (not inside and "entry" in rec)
            )
            if zone:
                previous = rec.get("inside")
                rec["inside"] = inside
                if op == "zone_enter":
                    keep = inside and previous is False
                if len(observations) < 32:
                    reason = "条件已满足" if keep else "等待从区外进入" if op == "zone_enter" else "累计时间不足"
                    if not inside:
                        reason = "离区，累计清零" if previous else "中心在区外"
                    elif previous is None:
                        reason = "新轨迹，尚未观察到区外位置" if op == "zone_enter" else "新轨迹，开始计时"
                    if dt >= 3 or dt < 0:
                        reason = "采样中断，重置轨迹"
                    observations.append(dict(trackId=tid, label=b.get("className"), inside=bool(inside),
                                             seconds=duration, hit=bool(keep), reason=reason))
            if not inside:
                rec.pop("entry", None)
        elif op == "pass":
            if not match(b, c["subject"]):
                continue
            refs = [q for q in boxes if match(q, c["reference"])]
            if not refs:
                continue
            inside = any(cv2.pointPolygonTest(polygon(q), pos, False) >= 0 for q in refs)
            keep = rec.get("inside", False) and not inside
            rec["inside"] = inside
        elif op == "cycle":
            points = b.get("points", [])
            if c["point"] >= len(points):
                continue
            y = points[c["point"]][1]
            seq = rec.setdefault("frames", [])
            if not seq or len(seq) > 240:
                seq.clear()
                rec.update(base=y, raised=False)
            seq.append([now, points])
            if rec["base"] - y >= c["amplitude"]:
                rec["raised"] = True
            keep = rec["raised"] and y >= rec["base"] - 0.15 * c["amplitude"]
            if keep:
                b["sequence"] = rec.pop("frames")
        else:
            if old is None or dt <= 0:
                continue
            delta = np.subtract(np.subtract(pos, old), shift)
            distance = math.hypot(*delta)
            if op == "speed":
                b["speed"] = round(distance * c["scale"] / dt, 4)
                keep = b["speed"] >= c["minimum"]
            elif op == "direction":
                keep = angle(delta, pts[1] - pts[0]) <= c["tolerance"]
            else:
                keep = (distance > c["threshold"]) == (c["motion"] == "移动")
        if keep:
            output.append(b)
    state["records"] = {k: v for k, v in records.items() if now - v["at"] < 3}
    return output


def merge_boxes(boxes, gap):
    result = []
    for b in boxes:
        x, y, r, t = bounds(b)
        for prev in list(result):
            l, m, u, v = bounds(prev)
            if b.get("className") == prev.get("className") and max(l - r, m - t, x - u, y - v) <= gap:
                result.remove(prev)
                x, y, r, t = min(x, l), min(y, m), max(r, u), max(t, v)
        result.append(dict(b, bbox=[x, y, r, t]))
    return result


def transform(kind, c, p, img, state, now, info):
    op = kind.split(".")[1]
    h, w = img.shape[:2]
    boxes = p.boxes
    pts = (
        np.int32(np.array(c.get("region") or c.get("line") or []) * [w, h])
        if kind in REGION_OPS | LINE_OPS
        else None
    )
    if kind in TRACK_OPS:
        p.boxes = track_filter(op, c, boxes, state, now, img, pts, info)
    elif op == "control":
        state["frame"] = state.get("frame", -1) + 1
        p.ready = c["enabled"] and state["frame"] % c["every"] == 0
    elif op == "timer":
        hm = datetime.fromtimestamp(now).strftime("%H:%M")
        start, end = c["start"], c["end"]
        p.ready = start <= hm < end if start < end else (hm >= start or hm < end)
    elif op in ("diff", "change", "pixels"):
        p.boxes = diff_image(img, op, c, state, pts)
    elif op in ("qr", "barcode"):
        p.boxes = read_codes(img, op, state)
    elif op == "gray":
        mask = cv2.fillPoly(np.zeros((h, w), np.uint8), [pts], 1)
        p.frame = img.copy()
        p.frame[mask > 0] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[mask > 0, None]
    elif op == "undistort":
        f = c["focal"]
        p.frame = cv2.undistort(
            img,
            np.float64([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]]),
            np.float64(list(map(float, c["coeffs"].split(",")))),
        )
    elif op == "panorama":
        p.frame = panorama(img, c)
    elif op == "render":
        p.frame = paint(img, boxes, c["thickness"])
    elif op == "count_delta":
        delta = len(boxes) - state.get("count", len(boxes))
        state["count"] = len(boxes)
        info["delta"] = delta
        p.empty_event = not boxes and delta < 0 and abs(delta) >= c["minimum"] and c["mode"] != "增加"
        if (
            abs(delta) < c["minimum"]
            or (c["mode"] == "增加" and delta < 0)
            or (c["mode"] == "减少" and delta > 0)
        ):
            p.boxes = []
    elif op == "merge":
        p.boxes = merge_boxes(boxes, c["gap"])
    elif op == "sort_box":
        i = ("从左向右", "从右向左", "从上到下", "从下到上").index(c["sort"])
        p.boxes = sorted(boxes, key=lambda b: bounds(b)[i // 2], reverse=bool(i % 2))
    elif op == "sort":
        p.boxes = sorted(
            boxes, key=area if c["sort"] == "面积" else lambda b: b.get("confidence", 0), reverse=True
        )[: int(c["limit"])]
    elif op == "watch":
        state["seen"] = state.get("seen", False) or any(match(b, c["subject"]) for b in boxes)
        p.boxes = [dict(b, seen=state["seen"]) for b in boxes if match(b, c["reference"])]
        if p.boxes:
            state["seen"] = False
    elif op in ("license_side", "license_fields"):
        content = "\n".join(str(b.get("text", "")) for b in boxes)
        fields = {}
        if op == "license_side":
            side = (
                "副页"
                if re.search("副页|档案编号|记录", content)
                else "正面"
                if re.search("驾驶证|准驾车型|初次领证", content)
                else "未知"
            )
            fields["side"] = side
        else:
            for field in (
                "证号",
                "姓名",
                "性别",
                "国籍",
                "住址",
                "出生日期",
                "初次领证日期",
                "准驾车型",
                "有效期限",
                "档案编号",
                "记录",
            ):
                found = re.search(field + r"[：:\s]*([^\n]+)", content)
                if found:
                    fields[field] = found[1].strip()
        p.boxes = [box(op, [0, 0, w, h], fields=fields)] if content else []
    elif op == "continuity":
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)
        if not c["labels"]:
            lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 30, minLineLength=30, maxLineGap=40)
            boxes = [
                box("line", [min(x, r), min(y, t), max(x, r) + 1, max(y, t) + 1], axis=[x, y, r, t])
                for x, y, r, t in ([] if lines is None else np.asarray(lines).reshape(-1, 4)[:100].tolist())
            ]
        result = []
        for b in boxes:
            if c["labels"] and not any(match(b, s.strip()) for s in c["labels"].split(",")):
                continue
            x, y, r, t = map(int, bounds(b))
            if "axis" in b:
                x, y, r, t = b["axis"]
                n = max(abs(r - x), abs(t - y)) + 1
                sample = edges[np.linspace(y, t, n).astype(int), np.linspace(x, r, n).astype(int)]
            else:
                crop = edges[max(y, 0) : t, max(x, 0) : r]
                if not crop.size:
                    continue
                sample = crop.max(axis=0 if r - x >= t - y else 1)
            gap = 1 - float(np.count_nonzero(sample)) / len(sample)
            result.append(dict(b, gap=gap, status="遮挡" if gap > c["threshold"] else "连续"))
        p.boxes = result
    else:
        output = []
        for b in boxes:
            x, y, r, t = bounds(b)
            bw, bh = r - x, t - y
            cx, cy = center(b)
            if op == "shape":
                if not (
                    c["minRatio"] <= bw / max(0.001, bh) <= c["maxRatio"]
                    and c["minArea"] <= area(b) / (w * h) <= c["maxArea"]
                ):
                    continue
            elif op in ("regex", "extract"):
                import regex

                try:
                    m = regex.search(
                        c["pattern"], str(b.get("text", b.get("className", "")))[:4096], timeout=0.01
                    )
                except TimeoutError as exc:
                    raise ValueError("正则表达式超时") from exc
                if not m:
                    continue
                if op == "extract":
                    b["text"] = m.group(c["index"])
            elif op in ("expression", "python", "key_expr"):
                values = dict(x=x, y=y, w=bw, h=bh, score=b.get("confidence", 0), count=len(boxes))
                for j, point in enumerate(b.get("points", [])):
                    values.update({f"{k}{j}": v for k, v in zip("xyp", point)})
                try:
                    v = evaluate(formula(c["expression"]), values)
                except (KeyError, ZeroDivisionError):
                    continue
                if op == "python":
                    b["value"] = v
                elif not v:
                    continue
            elif op in ("angle", "facing"):
                try:
                    a, d, *rest = [np.asarray(b["points"][int(j)][:2]) for j in c["points"].split(",")]
                except (KeyError, IndexError):
                    continue
                if op == "angle":
                    b["angle"] = angle(a - d, rest[0] - d)
                    if not c["lower"] <= b["angle"] <= c["upper"]:
                        continue
                elif angle(d - a, pts[1] - pts[0]) > c["tolerance"]:
                    continue
            elif op in ("position", "overlap", "area", "distance"):
                if not match(b, c["subject"]):
                    continue
                refs = [q for q in boxes if match(q, c["reference"]) and q is not b]
                if not refs:
                    continue
                q = min(refs, key=lambda a: math.dist(center(a), (cx, cy)))
                l, m, u, v = bounds(q)
                dx, dy = center(q)
                if op == "distance":
                    b["distance"] = math.dist(center(q), (cx, cy))
                    if b["distance"] > c["maximum"]:
                        continue
                if op == "overlap":
                    b["coverage"] = max(
                        cv2.intersectConvexConvex(polygon(b), polygon(a))[0] for a in refs
                    ) / max(1, cv2.contourArea(polygon(b)))
                    if b["coverage"] < c["threshold"]:
                        continue
                if op == "position" and not (
                    l <= cx <= u
                    and m <= cy <= v
                    and {
                        "内部": True,
                        "上半部": cy <= dy,
                        "下半部": cy >= dy,
                        "左半部": cx <= dx,
                        "右半部": cx >= dx,
                    }[c["side"]]
                ):
                    continue
                if op == "area":
                    b["areaRatio"] = area(b) / max(1, area(q))
                    if b["areaRatio"] < c["minimum"]:
                        continue
            elif op == "match":
                name, a, d = min(positions(c["positions"]), key=lambda q: math.dist(q[1:], (cx / w, cy / h)))
                if math.dist([a, d], [cx / w, cy / h]) > c["maximum"]:
                    continue
                b["position"] = name
            elif op == "select":
                if any(match(b, s.strip()) for s in c["labels"].split(",")) == c["exclude"]:
                    continue
            elif op == "extra":
                b["extra"] = {**b.get("extra", {}), c["key"]: c["value"]}
            elif op == "scale":
                dx, dy = bw * c["scale"] / 2, bh * c["scale"] / 2
                b["bbox"] = [max(0, cx - dx), max(0, cy - dy), min(w, cx + dx), min(h, cy + dy)]
            elif op == "split":
                if len(boxes) * c["rows"] * c["cols"] > 4096:
                    raise ValueError("拆分结果过多")
                for i in range(c["rows"]):
                    for j in range(c["cols"]):
                        output.append(
                            dict(
                                b,
                                bbox=[
                                    x + j * bw / c["cols"],
                                    y + i * bh / c["rows"],
                                    x + (j + 1) * bw / c["cols"],
                                    y + (i + 1) * bh / c["rows"],
                                ],
                            )
                        )
                continue
            else:
                raise ValueError("未支持的处理节点 " + op)
            output.append(b)
        p.boxes = output
    return p
