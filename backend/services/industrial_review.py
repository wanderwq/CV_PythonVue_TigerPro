"""Extra localization for offline SE5 review. Never substitute a production model."""
from pathlib import Path

import cv2

from services import se5_cascade as sc

# ONNX exports of the D runs. Only exact exports of the reviewed single-class
# weights are allowed. Never infer a factory state or a level from these boxes.
AUXILIARY = {
    sc.SLUDGE: ("b5a80117b11d8c8c19e27d7c0a7254a755daf1d4c3118fb5da221ca2ea08dc6e",
                "刮泥区候选", "仅辅助定位圆形沉淀池刮泥区，不能判断刮泥机运行状态"),
    sc.SPACER: ("911f74ca6e804a83ce05bf1e50595fb19e1966719df9751d48467472169d90e5",
                "间隔棒候选", "仅辅助定位间隔棒，不能判断缺陷"),
    sc.LEVEL: ("00c85362fbe909cce42f3325cc7d8aab8501ba63f844a820352d89cb55177dfd",
               "油位指示器候选", "仅辅助定位疑似油位指示器，不能读取液位，需排除普通仪表"),
}
DIRECTORY = Path(__file__).resolve().parents[1] / "runtime" / "se5"


def _views(padded_views, image):
    h, w = image.shape[:2]
    if padded_views:
        # A nearby fitting may span most of the frame. Keep the canvas bounded.
        ratio = min(1., 960 / max(w, h))
        rw, rh = max(1, round(w * ratio)), max(1, round(h * ratio))
        small = cv2.resize(image, (rw, rh))
        for factor in (1.5, 2., 1.3):
            dx, dy = round(rw*(factor-1)/2), round(rh*(factor-1)/2)
            padded = cv2.copyMakeBorder(small, dy, dy, dx, dx,
                                        cv2.BORDER_CONSTANT, value=(114, 114, 114))
            yield padded, (dx, dy, rw, rh), (0, 0, w, h), False
        return
    yield image, (0, 0, w, h), (0, 0, w, h), False
    yield cv2.flip(image, 1), (0, 0, w, h), (0, 0, w, h), True
    cw, ch = round(.7*w), round(.7*h)
    for u, v in ((0, 0), (1, 0), (0, 1), (1, 1), (.5, .5)):
        x, y = round(u*(w-cw)), round(v*(h-ch))
        yield image[y:y+ch, x:x+cw], (0, 0, cw, ch), (x, y, cw, ch), False


def _project(box, bounds, region, mirror, width, height):
    left, top, rw, rh = bounds
    x, y, w, h = region
    l, t, r, b = box
    if not (left <= l < r <= left+rw and top <= t < b <= top+rh):
        return
    if mirror:
        l, r = rw-r, rw-l
    if ((x and l <= 2) or (y and t <= 2) or
            (x+w < width and r >= rw-2) or (y+h < height and b >= rh-2)):
        return
    return [x+(l-left)*w/rw, y+(t-top)*h/rh, x+(r-left)*w/rw, y+(b-top)*h/rh]


def _candidates(key, image, run, threshold, *, padded=False):
    h, w = image.shape[:2]
    candidates = []
    for idx, (view, bounds, region, flip) in enumerate(_views(padded, image)):
        for d in run(view)[:32]:
            box = _project(d["bbox"], bounds, region, flip, w, h)
            if not box:
                continue
            l, t, r, b = box
            if min(r-l, b-t) < 16:
                continue
            if key == sc.SLUDGE and not .55 <= (r-l)/(b-t) <= 2.2:
                continue
            candidates.append((idx, box, d["confidence"]))
    for _, box, score in candidates:
        if score < threshold:
            continue
        votes = {j for j, other, _ in candidates if sc.overlap(box, other) >= .55}
        if len(votes) < 2:
            continue
        if key == sc.LEVEL:
            # A partial dial is easily confused with a manometer. Require a
            # full-image view. Slender sight glasses have different geometry.
            l, t, r, b = box
            aspect = (r-l)/(b-t)
            if not votes.intersection((0, 1)) or min(l, t, w-r, h-b) < 2:
                continue
            glass = .1 <= aspect <= .45 and b-t >= .25*h
            dial = .7 <= aspect <= 1.4 and (score >= .9 or len(votes) >= 6)
            if not (glass or dial):
                continue
        if key == sc.SPACER and not padded and not {0, 1}.issubset(votes):
            continue
        yield dict(bbox=box, confidence=score, viewCount=len(votes))


def _exclude_insulators(rows, image):
    from services import se5_detection as se

    if not rows:
        return []
    path = se.AUX[sc.INSULATOR]
    if not se.verified(path, sc.INSULATOR):
        raise RuntimeError("绝缘子复核模型缺失或校验失败")
    exclusions = se._predict(se._session(path, sc.INSULATOR), image, .4, .45, (0,), 32)
    return [d for d in rows if not any(sc.overlap(d["bbox"], p["bbox"]) >= .35 for p in exclusions)]


def supplement(detector, image, threshold, info):
    from services import se5_detection as se

    key = detector.key
    nms = info["nms"]
    rows = []
    if key == sc.SPACER:
        def reduced(view):
            return se._predict(detector.session, view, max(.15, threshold*.5), nms)

        rows = list(_candidates(key, image, reduced, max(.35, threshold), padded=True))
    if rows:
        name, raw, channel = se.LABELS[key][0], "electric_spacer_0", 0
        stage = "原模型近景缩放复核"
    else:
        sha, name, note = AUXILIARY[key]
        path = DIRECTORY / (key + "-review.onnx")
        if not path.is_file():
            info["review"] = "未安装辅助定位权重，仅返回原模型结果"
            return []
        with se._LOCK:
            session = se._load(str(path), sha)
        info.update(localizer=key+"-D", review=note, localizerProvider=session.get_providers()[0])
        raw, channel = key+"-region", len(se.LABELS[key])
        stage = "微调版 D 多视野辅助定位"
        minimum = {sc.SLUDGE: .10, sc.LEVEL: .55, sc.SPACER: .9}[key]
        support = max(.05, threshold*.4, .6 if key == sc.SPACER else 0.)

        def run(view):
            return se._predict(session, view, support, nms)

        rows = list(_candidates(key, image, run, max(minimum, threshold)))
    if key == sc.SPACER:
        rows = _exclude_insulators(rows, image)
    for d in rows:
        d.update(classId=channel, className=name, rawClassName=raw, se5Model=key, stage=stage,
                 reviewOnly=True, alarmEligible=False, replayEligible=key == sc.SPACER and "localizer" not in info)
    rows = se._nms(rows, nms, 32)
    for d in rows:
        d.update(bbox=[round(x, 1) for x in d["bbox"]], confidence=round(d["confidence"], 4))
    if rows and key == sc.SPACER and "localizer" not in info:
        info["scaledReview"] = True
        info["review"] = "间隔棒近景定位，仅供复核，不能判断缺陷"
    info["localCount"] = info.get("localCount", 0) + len(rows)
    return rows


# Separate from the still-image localizer. One tracker per uploaded video.
SPACER_VIDEO_SHA = "29586f8c6611c82b67a3a7a8b2586009b0d022763cce8156fec7ff9ea9475343"


class SpacerVideoReview:
    """Preserve corroborated original hits and confirm new fittings across frames."""

    def __init__(self, detector):
        from services import se5_detection as se
        from services.se5_replay import Tracks

        if not isinstance(detector, se.Detector) or detector.key != sc.SPACER:
            raise ValueError("仅支持已校验的间隔棒原模型")
        self.detector = detector
        self.tracks = Tracks()
        self.original_tracks = Tracks()
        self.frames = 0
        self.session = None
        path = DIRECTORY / (sc.SPACER + "-video.onnx")
        if path.is_file():
            with se._LOCK:
                self.session = se._load(str(path), SPACER_VIDEO_SHA)

    def stats(self):
        if self.session is None:
            return dict(enabled=False, review="未安装视频辅助权重，仅返回原模型结果")
        return dict(enabled=True, localizer=sc.SPACER+"-G", confirmedFrames=self.frames,
                    provider=self.session.get_providers()[0], review="间隔棒候选仅供人工复核，不判断缺陷")

    def _candidates(self, image, threshold, nms):
        from services import se5_detection as se

        if min(image.shape[:2]) < 48 or se._uniform_frame(image):
            return []
        h, w = image.shape[:2]
        # Oblique fittings are sensitive to orientation. A single strong view or
        # agreement across views is required before the temporal check.
        floor = max(.35, threshold)
        direct = se._predict(self.session, image, floor, nms, (0,), 32)
        mirror = se._predict(self.session, cv2.flip(image, 1), floor, nms, (0,), 32)
        for row in mirror:
            x, y, r, b = row["bbox"]
            row["bbox"] = [w-r, y, w-x, b]
        rows = [d for view, other in ((direct, mirror), (mirror, direct))
                for d in view if d["confidence"] >= .50 or any(
                    sc.overlap(d["bbox"], p["bbox"]) >= .5 for p in other)]
        candidates = []
        for row in se._nms(rows, nms, 32):
            box = row["bbox"]
            x, y, r, b = box
            if min(r-x, b-y) < 16 or (r-x)*(b-y) > .55*w*h:
                continue
            # An edge-clipped fitting may be a fragment of unrelated equipment.
            if min(x, y, w-r, h-b) <= 2:
                continue
            row.update(classId=len(se.LABELS[sc.SPACER]), className="间隔棒候选",
                       rawClassName=sc.SPACER+"-video", se5Model=sc.SPACER,
                       stage="视频连续帧复核", reviewOnly=True, alarmEligible=False, replayEligible=False)
            candidates.append(row)
        return _exclude_insulators(candidates, image)

    def predict(self, image, conf, seconds):
        rows, info = self.detector.predict(image, conf)
        if self.session is None:
            return rows, info
        # Track both streams independently so an isolated hit cannot reset an
        # established track. Never interpolate a missing detection.
        candidates = self._candidates(image, float(conf), info["nms"])
        confirmed = [row for row, track in self.tracks.advance(candidates, seconds)
                     if track["count"] >= 3]
        original = [row for row, track in self.original_tracks.advance(rows, seconds)
                    if track["count"] >= 4 or any(
                        sc.overlap(row["bbox"], d["bbox"]) >= .4 for d in confirmed)]
        extra = [d for d in confirmed if not any(
            sc.overlap(row["bbox"], d["bbox"]) >= .4 for row in original)]
        if extra:
            self.frames += 1
            info["localCount"] = info.get("localCount", 0) + len(extra)
        return original + extra, info
