"""Spatial checks for original SE5 heads. All returned boxes use source pixels."""
SCREEN = "bm-metro-black-screen"
ROAD = "bm-traffic-falling"
CLASSROOM = "bm-student-behavior"
COVER = "bm-cover-broken"
ROPE = "bm-minor-multi-rope"
LAMP = "bm-miner-lamp"
HEAD = "bm-head"
LID = "bm-manhole-cover"
VEHICLE = "bm-vehicle-tiny"
PEOPLE = "bm-people"
WORKFLOWS = {
    SCREEN: "屏幕定位 → 亮暗互斥与局部亮度复核",
    ROAD: "路面候选 → 排除人员与车辆 → 静止跟踪",
    CLASSROOM: "举手检测 → 头部关联 → 同人持续确认",
    COVER: "井盖定位 → 局部破损复核",
    ROPE: "人体定位 → 个人装备裁剪与关联",
    LAMP: "头部定位 → 矿灯与朝向复核",
}


def area(a):
    return max(0, a[2]-a[0]) * max(0, a[3]-a[1])


def intersection(a, b):
    return area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def overlap(a, b):
    inter = intersection(a, b)
    return inter / max(area(a) + area(b) - inter, 1e-9)


def associate(rows, parents, *, unique=False):
    """A child has one owner. Ambiguous cross-person fittings stay unassigned."""
    candidates = []
    for i, row in enumerate(rows):
        a = row["bbox"]
        scores = []
        for j, parent in enumerate(parents):
            b = parent["bbox"]
            covered = intersection(a, b) / max(1, area(b if unique else a))
            if covered < .55:
                continue
            distance = abs((a[0]+a[2]-b[0]-b[2])*.5) / max(1, a[2]-a[0] if unique else b[2]-b[0])
            scores.append((covered - .5*distance, i, j))
        scores.sort(reverse=True)
        if scores and (len(scores) == 1 or scores[0][0]-scores[1][0] > .045):
            candidates.append(scores[0])
    used = set()
    for _, i, j in sorted(candidates, reverse=True):
        if unique and j in used:
            continue
        used.add(j)
        rows[i].update(parentIndex=j, parentBox=parents[j]["bbox"])
    return [r for r in rows if "parentIndex" in r]


def _tiles(key, image, run):
    """Four overlapping crops only. Do not import boxes cut by internal seams."""
    from services.se5_detection import _project

    h, w = image.shape[:2]
    ch, cw = int(h * .65), int(w * .65)
    if min(ch, cw) < 64:
        return []
    rows = []
    for t in (0, h-ch):
        for l in (0, w-cw):
            hits = run(key, image[t:t+ch, l:l+cw])
            kept = []
            for hit in hits:
                x, y, r, b = hit["bbox"]
                if (l and x <= 2) or (t and y <= 2) or (not l and r >= cw-2) or (not t and b >= ch-2):
                    continue
                kept.append(hit)
            rows.extend(_project(kept, (l, t, l+cw, t+ch), "重叠切片"))
    return rows


def cascade(key, image, run, iou):
    import cv2
    import numpy as np
    from services.se5_detection import _local, _nms, _window

    info = dict(workflow=WORKFLOWS[key], regions=0)
    whole = run(key, image)
    info["rawCount"] = len(whole)
    if key == SCREEN:
        rows = _nms(whole, iou, 32, shared=True)
        for row in rows:
            l, t, r, b = _window(row["bbox"], image.shape, -.09)
            if min(r-l, b-t) < 8:
                row["alarmEligible"] = False
                continue
            gray = cv2.cvtColor(image[t:b, l:r], cv2.COLOR_BGR2GRAY)
            row["brightnessP95"] = round(float(np.percentile(gray, 95)), 1)
            # Bright text on a black background is common on working LED panels.
            if row["classId"] == 1 and (row["brightnessP95"] > 75 or np.mean(gray > 135) > .012):
                row["alarmEligible"] = False
                row["stage"] = "存在亮区，需复核"
        return rows, info

    if key == ROAD:
        if image.shape[1] >= 480:
            tiles = _tiles(key, image, run)
            info["tileCount"] = len(tiles)
            whole = _nms(whole + tiles, iou, 64)
        if not whole:
            return [], info
        excluded = run(VEHICLE, image) + run(PEOPLE, image)
        rows = []
        for row in whole:
            a = row["bbox"]
            if area(a) > .2 * image.shape[0] * image.shape[1]:
                continue
            if any(intersection(a, b["bbox"]) > .5 * min(area(a), area(b["bbox"])) for b in excluded):
                continue
            rows.append(row)
        info.update(excluded=len(whole)-len(rows), review="请在 EVA 限定行车区域，静止遗留物不等于抛洒过程")
        return rows, info

    if key == CLASSROOM:
        heads = run(HEAD, image)
        if len(heads) >= 6 and image.shape[1] >= 768:
            tiles = _tiles(key, image, run)
            info["tileCount"] = len(tiles)
            whole = _nms(whole + tiles, min(iou, .38), 100)
        owned = associate(whole, heads, unique=True)
        # Keep unmatched proposals visible for review but never time them as events.
        rows = list(owned)
        for row in whole:
            if "parentIndex" not in row:
                rows.append(dict(row, alarmEligible=False, stage="未关联头部，待复核"))
        info.update(regions=len(heads), associated=len(owned))
        return rows, info

    parent_key, margin = {COVER: (LID, .15), ROPE: (PEOPLE, .08), LAMP: (HEAD, .26)}[key]
    parents = _nms(run(parent_key, image), .5, 13, shared=True)
    info.update(regions=min(len(parents), 12), truncated=len(parents) > 12)
    parents = parents[:12]
    if not parents:
        info["review"] = "未定位到上游目标，无法判断"
        return [], info
    local = _local(run, image, parents, key, "局部复核", margin, 12)
    if key == COVER:
        # Require agreement on the same part between the scene and the local view.
        rows = [a for a in whole if any(overlap(a["bbox"], b["bbox"]) >= .35 for b in local)]
        for row in rows:
            row["stage"] = "整图与局部一致"
    else:
        rows = _nms(local + whole, iou, 100)
        if key == LAMP:
            rows = [r for r in rows if r["classId"] == 0] + _nms(
                [r for r in rows if r["classId"] != 0], iou, 24, shared=True)
    rows = associate(rows, parents)
    if key == ROPE:
        # A high belt score alone often means a reflective vest. A buckle must
        # belong to the same worker and intersect the belt before showing it.
        buckles = [r for r in rows if r["classId"] in (1, 3) and r["confidence"] >= .35]
        rows = [r for r in rows if r["classId"] != 2 or any(
            b["parentIndex"] == r["parentIndex"]
            and intersection(b["bbox"], _window(r["bbox"], image.shape, .12)) >= .5 * area(b["bbox"])
            for b in buckles)]
    info.update(localCount=len(local), associated=len(rows))
    return rows, info
