"""Visual checks for the offline offshore workbench. No video IDs or labels as inputs."""
from collections import deque
from math import isfinite

import cv2
import numpy as np

REASONS = {
    "flare": "火焰位于已确认的火炬区",
    "fog": "疑似大范围云雾",
    "glare": "疑似强光过曝",
    "reflection": "疑似水面反光",
}


def validate_zone(zone):
    """Only a manually confirmed, normalized rectangle for this analysis."""
    if zone is None:
        return None
    if (not isinstance(zone, (list, tuple)) or len(zone) != 4 or
            any(type(v) not in (int, float) or not (0 <= v <= 1 and isfinite(v)) for v in zone)):
        raise ValueError("火炬区域坐标无效")
    x, y, u, v = zone
    if u - x < .02 or v - y < .02 or (u - x) * (v - y) > .35:
        raise ValueError("请贴近火炬范围框选，宽高至少 2%，面积最多占画面 35%")
    return tuple(zone)


def _classify(box, image, sky, zone, fog_layer):
    """Use fixed-size images so density thresholds are independent of camera resolution."""
    x, y, u, v = box["rect"]
    width, height = u - x, v - y
    if min(width, height) <= 0:
        return None
    label = box["label"].lower()
    flame = "fire" in label or "flame" in label
    if flame and zone and x >= zone[0] and y >= zone[1] and u <= zone[2] and v <= zone[3]:
        return "flare"
    if zone and flame:
        # A flame outside the operator's boundary always remains actionable.
        return None

    left, top, right, bottom = np.rint(np.array([x, y, u, v]) * [320, 180, 320, 180]).astype(int)
    crop = image[top:bottom, left:right]
    if min(crop.shape[:2]) < 4:
        return None
    hue, sat, val = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    warm = ((hue <= 30) & (sat >= 100) & (val > 170)).mean()
    if "smoke" in label and not flame:
        # Broad, diffuse layers with a bright sky. Keep localized plumes and warm cores.
        broad = width >= .30 and width * height >= .08
        # A low-texture cloud layer can split at structures or at the frame edge.
        fragment = fog_layer and width >= .18 and width * height >= .035
        if (broad or fragment) and width >= .65 * height and sky > 155 and sat.mean() < 110 and warm < .01:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            edge_limit = .055 if fragment and (x < .02 or u > .98) else .035
            if (cv2.Canny(gray, 50, 100) > 0).mean() < edge_limit:
                return "fog"
        return None
    if not flame:
        return None
    white = (val >= 245) & (sat < 65)
    if (sky >= 140 and y < .45 and white.mean() > .3 and val.mean() > 205
            and warm < .09 and (x < .03 or u > .97 or y < .03)):
        return "glare"
    # Multiple small specular highlights on a cool, horizontal surface.
    if (y >= .40 and width > height and warm < .01 and .015 <= white.mean() < .35
            and (crop[:, :, 0] >= crop[:, :, 2]).mean() > .60):
        count, _, stats, _ = cv2.connectedComponentsWithStats(white.astype(np.uint8))
        areas = stats[1:, cv2.CC_STAT_AREA]
        if count >= 5 and (areas >= 2).sum() >= 4 and areas.max() < .45 * white.sum():
            return "reflection"
    return None


class SceneReview:
    """A separate review channel. Never discard a coexisting unmatched detection."""

    def __init__(self, zone=None):
        self.zone = validate_zone(zone)
        self.history = deque(maxlen=6)

    def inspect(self, frame, detections):
        if not detections:
            self.history.append(None)
            return None
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (320, 180), interpolation=cv2.INTER_AREA)
        sky = float(small[:50].mean())
        reasons = set()
        fog_layer = "fog" in self.history
        for det in detections:
            rect = np.clip(np.array(det["bbox"]) / [w, h, w, h], 0, 1)
            reason = _classify({"rect": rect, "label": det["label"]}, small, sky, self.zone, fog_layer)
            reasons.add(reason)
        # Mixed evidence, including smoke next to a flare, takes precedence.
        reason = reasons.pop() if len(reasons) == 1 else None
        self.history.append(reason)
        window = 6 if reason == "fog" else 3
        return reason if reason and list(self.history)[-window:].count(reason) >= 2 else None
