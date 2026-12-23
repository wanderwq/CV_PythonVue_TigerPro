"""Spatial checks for original SE5 heads. All returned boxes use source pixels."""
SCREEN = "bm-metro-black-screen"
ROAD = "bm-traffic-falling"
CLASSROOM = "bm-student-behavior"
COVER = "bm-cover-broken"
ROPE = "bm-minor-multi-rope"
LAMP = "bm-miner-lamp"
HEAD = "bm-head"
HAND = "bm-hand"
INSULATOR = "bm-jyz"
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


# These are local review policies, not factory alarm thresholds. The detector's
# own confidence setting also applies. Never synthesize a detection from a crop.
COAL, SLUDGE = "bm-coal-other", "bm-sludge-machine"
WEAPON, KIT = "bm-weapon", "bm-minor-aid-kit"
ACCIDENT, PICKUP = "bm-traffic-accident", "bm-minor-shoplift"
LEVEL, WIRE = "bm-oil-level", "bm-wire-broken"
PHOTO, SPACER = "bm-snapshot-spy", "bm-electric-spacer"

# Minimum confidence for replay, observed seconds, cooldown seconds.
PREVIEWS = {
    COAL: (.45, .5, 10), SLUDGE: (.35, 3, 30),
    WEAPON: (.50, .75, 10), KIT: (.40, 1, 10),
    ACCIDENT: (.30, 10, 60), PICKUP: (.45, 1, 10),
    LEVEL: (.45, 2, 30), WIRE: (.55, 1, 20),
    PHOTO: (.40, 1, 10), SPACER: (.35, 1, 20),
}
WORKFLOWS.update({
    COAL: "输送方向候选 → 煤流局部复核",
    SLUDGE: "池体轮廓 → 同一工况通道持续复核",
    WEAPON: "人员及近景切片 → 持物区域复核",
    KIT: "箱体轮廓 → 双视野复核",
    ACCIDENT: "车辆定位 → 车辆邻域 → 持续性复核",
    PICKUP: "人员定位 → 同人取物候选",
    LEVEL: "仪表轮廓 → 液位区域复核",
    WIRE: "线段定位 → 同通道多视野复核",
    PHOTO: "人员定位 → 同人拍摄动作候选",
    SPACER: "线路定位 → 排除绝缘子 → 间隔棒多视野复核",
})


def _industrial_regions(image, key):
    """At most two structural proposals. Coordinates refer to the original frame."""
    import cv2
    from services.se5_detection import _window

    h, w = image.shape[:2]
    scale = min(1., 512 / max(w, h))
    small = cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 140)
    proposals = []
    if key in (WIRE, SPACER, COAL):
        length = max(24, int(min(gray.shape)*.22))
        lines = cv2.HoughLinesP(edges, 1, .01745, 35, minLineLength=length, maxLineGap=12)
        for (x, y, u, v) in (() if lines is None else lines[:, 0]):
            span = max(abs(int(u-x)), abs(int(v-y)))
            radius = min(min(gray.shape)*.43, max(length, span*.65))
            cx, cy = float(x+u)/2, float(y+v)/2
            proposals.append((span, (cx-radius, cy-radius, cx+radius, cy+radius)))
    else:
        for contour in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
            x, y, width, height = cv2.boundingRect(contour)
            if min(width, height) < 18 or not .38 <= width / height <= 2.6:
                continue
            size = width*height
            if size > gray.size*.65 or cv2.contourArea(contour) < .33*size:
                continue
            proposals.append((size, (x, y, x+width, y+height)))
    regions = []
    for _, box in sorted(proposals, reverse=True):
        rect = _window([v/scale for v in box], image.shape, .45 if key in (LEVEL, KIT, SLUDGE) else 0)
        if min(rect[2]-rect[0], rect[3]-rect[1]) < 48 or any(overlap(rect, r) > .55 for r in regions):
            continue
        regions.append(rect)
        if len(regions) == 2:
            break
    return regions


def _inspect_crops(key, image, run, windows, rows, used, budget):
    from services.se5_detection import _project

    h, w = image.shape[:2]
    for rect, stage in windows:
        if len(used) >= budget + 1:
            break
        l, t, r, b = rect
        if min(r-l, b-t) < 48 or any(overlap(rect, old) > .90 for old in used):
            continue
        used.append(rect)
        for hit in run(key, image[t:b, l:r])[:24]:
            x, y, u, v = hit["bbox"]
            # Reject cuts at internal seams, but allow genuine image borders.
            if (l and x <= 2) or (t and y <= 2) or (r < w and u >= r-l-2) or (b < h and v >= b-t-2):
                continue
            rows.extend(_project([hit], rect, stage))


def _views(d, rows):
    return {(tuple(r.get("cropBox", ())), r.get("viewScale", 1))
            for r in rows if r["classId"] == d["classId"]
            and r.get("parentIndex") == d.get("parentIndex") and overlap(d["bbox"], r["bbox"]) >= .4}


def _kit_context(image, run):
    """Near-field kits can fill the frame. Recreate two more distant views."""
    import cv2

    h, w = image.shape[:2]
    scale = min(1., 600 / max(h, w))
    rh, rw = max(1, round(h*scale)), max(1, round(w*scale))
    small = cv2.resize(image, (rw, rh))
    for zoom in (2., 2.75):
        top, left = int(rh*(zoom-1)/2), int(rw*(zoom-1)/2)
        canvas = cv2.copyMakeBorder(small, top, top, left, left,
                                    cv2.BORDER_CONSTANT | cv2.BORDER_ISOLATED, value=(114, 114, 114))
        for row in run(KIT, canvas)[:24]:
            l, t, r, b = row["bbox"]
            if left <= l < r <= left+rw and top <= t < b <= top+rh:
                yield dict(row, viewScale=1/zoom, stage="近景缩小复核",
                           bbox=[(l-left)*w/rw, (t-top)*h/rh, (r-left)*w/rw, (b-top)*h/rh])


def _review_regions(key, image, run, iou, whole, info):
    from services.se5_detection import _nms, _window

    h, w = image.shape[:2]
    people = key in (PICKUP, PHOTO, WEAPON)
    parents = []
    windows = []
    if people or key == ACCIDENT:
        parents = run(PEOPLE if people else VEHICLE, image)
        info["parentCount"] = len(parents)
        if not parents and key in (PICKUP, ACCIDENT):
            info["review"] = "前置目标未检出，无法确认候选"
            return [], info
        if key in (WEAPON, PHOTO):
            hands = run(HAND, image)
            info["handCount"] = len(hands)
            windows.extend((_window(p["bbox"], image.shape, 1.25), "手部") for p in hands[:2])
            if key == PHOTO and not parents:
                parents = [dict(bbox=list(rect)) for rect, _ in windows]
                if not parents:
                    info["review"] = "未定位到人员或手部，无法确认拍摄动作"
                    return [], info
        for p in parents[:4]:
            windows.append((_window(p["bbox"], image.shape, .36 if key != PICKUP else .1), "人员" if people else "车辆"))
    else:
        windows.extend((box, "结构定位") for box in _industrial_regions(image, key))
    if key != ACCIDENT:
        for x, y in ((0, 0), (1, 0), (0, 1), (1, 1), (.5, .5)):
            l, t = round(.35*w*x), round(.35*h*y)
            windows.append(((l, t, l+round(.65*w), t+round(.65*h)), "局部切片"))
    rows = [dict(d, stage="整图") for d in whole]
    used = [(0, 0, w, h)]
    if key == KIT:
        rows.extend(_kit_context(image, run))
    budget = 4 if key == KIT else 6
    _inspect_crops(key, image, run, windows, rows, used, budget)

    # An isolated tile can either be a seam artefact or a small object. Test a
    # second context around the strongest such candidate, without lowering scores.
    for hit in sorted(rows, key=lambda r: -r["confidence"]):
        if len(_views(hit, rows)) == 1:
            check = _window(hit["bbox"], image.shape, .65)
            _inspect_crops(key, image, run, [(check, "二次复核")], rows, used, budget+1)
            break
    info.update(regions=len(used)-1, localCount=len(rows)-len(whole))
    if key in (PICKUP, PHOTO):
        rows = associate(rows, parents)
    if key == ACCIDENT:
        for d in rows:
            matches = [(overlap(p["bbox"], d["bbox"]), j) for j, p in enumerate(parents)
                       if overlap(p["bbox"], d["bbox"]) >= .2]
            if matches:
                _, j = max(matches)
                d.update(parentBox=parents[j]["bbox"], parentIndex=j)
        rows = [d for d in rows if "parentBox" in d]
    excluded = run(INSULATOR, image) if key == SPACER and rows else []
    accepted = []
    for d in rows:
        box = d["bbox"]
        count = len(_views(d, rows))
        consistent = count >= 2
        if "cropBox" in d and not consistent:
            continue
        if key in (WIRE, SPACER, WEAPON) and area(box) > .55*w*h:
            continue
        if key == SPACER:
            # Distant strings below this size can look just like spacer fittings.
            if min(box[2]-box[0], box[3]-box[1]) < 16 or any(
                    overlap(box, p["bbox"]) >= .35 for p in excluded):
                continue
        if key == WIRE and (count < 3 or min(box[0], box[1], w-box[2], h-box[3]) <= 2):
            continue
        if key in (COAL, KIT, WIRE) and (not consistent or d["confidence"] < PREVIEWS[key][0]):
            continue
        if key == KIT and (area(box) < .012*w*h or not .45 <= (box[2]-box[0])/(box[3]-box[1]) <= 2.5):
            continue
        if key == ACCIDENT and d["confidence"] < .30:
            continue
        d.update(viewCount=count, alarmEligible=False,
                 replayEligible=consistent and d["confidence"] >= PREVIEWS[key][0])
        accepted.append(d)
    info["review"] = "仅供离线复核，候选不代表违规或故障" if accepted else "未获得可靠定位，请检查画面和目标尺度"
    return _nms(accepted, iou, 100), info


def cascade(key, image, run, iou):
    import cv2
    import numpy as np
    from services.se5_detection import _local, _nms, _window

    info = dict(workflow=WORKFLOWS[key], regions=0)
    whole = run(key, image)
    info["rawCount"] = len(whole)
    if key in PREVIEWS:
        return _review_regions(key, image, run, iou, whole, info)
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
