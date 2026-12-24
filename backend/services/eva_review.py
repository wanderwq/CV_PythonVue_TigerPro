"""Per-frame, non-destructive review annotations and typed output branches for EVA."""

import math
from collections import Counter

import cv2
import numpy as np

from services.eva_geometry import _caption

NESTED = "logic.nested_review"
BANDS = "logic.confidence_bands"
PORTS = {
    NESTED: {"frame": "全部", "clear": "常规", "review": "复核"},
    BANDS: {"frame": "全部", "high": "高分", "medium": "中分", "low": "低分", "review": "复核"},
}
FIELDS = {NESTED: "nestedReview", BANDS: "confidenceBand"}
COLORS = {
    "review": (68, 127, 255),
    "clear": (133, 222, 55),
    "high": (133, 222, 55),
    "medium": (233, 186, 51),
    "low": (209, 196, 183),
}
CODES = {"review": "R", "clear": "OK", "high": "H", "medium": "M", "low": "L"}


def validate(kind, cfg, upstream):
    if not upstream:
        raise ValueError("复核和分级组件需要上游检测结果")
    if kind == BANDS and cfg["medium"] >= cfg["high"]:
        raise ValueError("中分下限必须小于高分下限")


def routes(raw_edges, edges, nodes):
    """Ordinary source handles and legacy [from, to] edges still carry the full frame."""
    result = {}
    for raw, (src, dest) in zip(raw_edges, edges):
        handle = raw.get("sourceHandle") if isinstance(raw, dict) else None
        if not handle or handle == "source":
            continue
        kind = nodes[src]["type"]
        if kind not in PORTS:
            continue
        if (
            not isinstance(handle, str)
            or not handle.startswith("out-")
            or handle[4:] not in PORTS[kind]
            or handle == "out-frame"
        ):
            raise ValueError("无效的复核或置信度分支端口")
        result.setdefault(dest, {})[src] = handle[4:]
    return result


def _score(b):
    v = b.get("confidence")
    if type(v) in (float, int) and 0 <= v <= 1:
        return v
    return None


def _class(b):
    return b.get("rawClassName") or b.get("className") or b.get("classId")


def _nested(boxes, cfg):
    if not boxes:
        return
    coords = np.array([b["bbox"][:4] for b in boxes], dtype=float)
    scores = np.array([_score(b) if _score(b) is not None else -1 for b in boxes])
    classes = np.array([_class(b) for b in boxes], dtype=object)
    size = coords[:, 2:] - coords[:, :2]
    areas = size[:, 0] * size[:, 1]
    valid = np.isfinite(coords).all(axis=1) & (size > 0).all(axis=1) & (scores >= 0)
    # Vectorize one outer box at a time to bound temporary memory for dense scenes.
    for i, b in enumerate(boxes):
        if not valid[i]:
            yield dict(route="review", reason="框或置信度无效")
            continue
        eligible = valid & (areas * cfg["areaRatio"] <= areas[i]) & (scores > scores[i])
        eligible &= scores - scores[i] + 1e-10 >= cfg["scoreGap"]
        if cfg["sameClass"]:
            eligible &= classes == classes[i]
        ids = np.flatnonzero(eligible)
        if ids.size:
            widths = np.minimum(coords[i, 2:], coords[ids, 2:]) - np.maximum(coords[i, :2], coords[ids, :2])
            cover = np.maximum(0, widths).prod(axis=1) / areas[ids]
            matches = ids[cover + 1e-10 >= cfg["containment"]]
            if matches.size:
                j = int(matches[np.argmax(scores[matches])])
                yield dict(
                    route="review",
                    reason="包含更高分小框",
                    innerIndex=j + 1,
                    innerId=boxes[j].get("detectionId"),
                    innerScore=float(scores[j]),
                    coverage=round(float(cover[np.searchsorted(ids, j)]), 4),
                    ratio=round(float(areas[i] / areas[j]), 3),
                )
                continue
        yield dict(route="clear", reason="未命中嵌套规则")


def _band(b, cfg):
    score = _score(b)
    if score is None:
        return dict(route="review", reason="无有效置信度")
    if b.get("nestedReview", {}).get("route") == "review":
        return dict(route="review", reason="嵌套复核优先")
    if score >= cfg["high"]:
        return dict(route="high", reason="达到高分下限")
    if score >= cfg["medium"]:
        return dict(route="medium", reason="达到中分下限")
    return dict(route="low", reason="低于中分下限")


def apply(kind, cfg, packet, info):
    boxes = packet.boxes
    results = _nested(boxes, cfg) if kind == NESTED else (_band(b, cfg) for b in boxes)
    field = FIELDS[kind]
    counts = Counter()
    rows = []
    for i, (b, decision) in enumerate(zip(boxes, results)):
        b[field] = decision
        counts[decision["route"]] += 1
        if i < 32:
            rows.append(dict(decision, index=i + 1, score=_score(b), label=_class(b)))
    info["review"] = dict(rows=rows, counts={k: counts[k] for k in PORTS[kind] if k != "frame"})
    return packet


def preview(kind, packet, img):
    if kind not in PORTS or not packet.ready:
        return None
    canvas = img.copy()
    labels = {}
    for i, b in enumerate(packet.boxes):
        route = b[FIELDS[kind]]["route"]
        color = COLORS[route]
        if not all(math.isfinite(v) for v in b["bbox"][:4]):
            continue
        rect = tuple(map(int, b["bbox"][:4]))
        cv2.rectangle(canvas, rect[:2], rect[2:], color, 2)
        if i < 32:
            score = _score(b)
            text = f"{i + 1} {CODES[route]} " + ("?" if score is None else f"{score:.2f}")
            place = _caption(rect, text, canvas.shape, labels)
            if place:
                labels[place] = (text, color)
    for (x, y, r, b), (text, color) in labels.items():
        cv2.rectangle(canvas, (x, y), (r - 1, b - 1), (18, 27, 33), -1)
        cv2.putText(canvas, text, (x + 4, b - 8), 0, 0.5, color, 1, cv2.LINE_AA)
    return canvas
