"""Explicitly configured runtime connectors. No destination or executable comes from a DAG."""

import base64
import json
import os
import subprocess
import threading
from collections import deque
from functools import lru_cache
from urllib.parse import urlsplit

import cv2
import numpy as np

from services.eva_catalog import REMOTE
from services.eva_operations import box, paint


def encoded(img, quality=85):
    if quality == "PNG":
        return cv2.imencode(".png", img)[1].tobytes()
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])[1].tobytes()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def service(kind, alias):
    try:
        entry = json.loads(os.environ.get("EVA_SERVICES", "{}")).get(alias, {})
    except (ValueError, AttributeError) as exc:
        raise ValueError("服务目录配置无效") from exc
    if not isinstance(entry, dict) or not alias or entry.get("type") != kind or not entry.get("url"):
        raise ValueError(f"{kind} 未配置匹配的服务别名")
    scheme = urlsplit(entry["url"]).scheme
    allowed = {"sink.video": {"rtmp", "rtsp", "rtmps"}, "sink.preview": {"tcp"}, "sink.zmq": {"tcp"}}.get(
        kind, {"http", "https"}
    )
    if scheme not in allowed:
        raise ValueError(f"{kind} 服务协议不支持")
    return entry


def preflight(norm):
    if norm["nodes"][norm["sourceId"]]["type"] == "source.image":
        raise ValueError("图片输入请使用单图调试或图片运行接口")
    for n in norm["nodes"].values():
        if n["type"] in REMOTE:
            service(n["type"], n["config"].get("service"))
            if n["type"] in ("sink.zmq", "sink.preview"):
                from importlib.util import find_spec

                if not find_spec("zmq"):
                    raise ValueError("需要安装 pyzmq")


def post_http(entry, data, read):
    import requests

    headers = {"Authorization": "Bearer " + entry["token"]} if entry.get("token") else {}
    try:
        with requests.post(
            entry["url"], json=data, headers=headers, timeout=(2, 6), allow_redirects=False, stream=True
        ) as r:
            if not 200 <= r.status_code < 300:
                raise ValueError("服务响应异常")
            if read:
                payload = r.raw.read(2097153, decode_content=True)
                if len(payload) > 2097152:
                    raise ValueError("服务返回过大")
                return json.loads(payload)
    except Exception as exc:
        raise ValueError("服务调用失败，请检查网关状态和返回格式") from exc


def finish(state):
    if sock := state.pop("socket", None):
        sock.close(0)
    if proc := state.pop("ffmpeg", None):
        try:
            proc.stdin.close()
            proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait()


def send_video(entry, pic, c, state):
    h, w = pic.shape[:2]
    if state.get("size") != (w, h):
        finish(state)
    if "ffmpeg" not in state:
        transport = (
            ["-f", "rtsp", "-rtsp_transport", "tcp"] if entry["url"].startswith("rtsp:") else ["-f", "flv"]
        )
        codec = "libx264" if c["codec"] == "H264" else "libx265"
        args = [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(c["fps"]),
            "-i",
            "pipe:0",
            "-an",
            "-vcodec",
            codec,
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            *transport,
            entry["url"],
        ]
        proc = state["ffmpeg"] = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0
        )
        os.set_blocking(proc.stdin.fileno(), False)
        state["size"] = (w, h)
    import select
    import time

    proc = state["ffmpeg"]
    data = memoryview(pic.tobytes())
    deadline = time.monotonic() + 2
    try:
        while data:
            if not select.select([], [proc.stdin], [], max(0, deadline - time.monotonic()))[1]:
                raise TimeoutError
            n = proc.stdin.write(data)
            if n:
                data = data[n:]
    except OSError as exc:
        finish(state)
        raise ValueError("视频推流中断") from exc


def remote(kind, c, p, img, state, now, camera):
    entry = service(kind, c["service"])
    if now - state.get("sent", -1e9) < c.get("interval", 0):
        return
    data = dict(cameraId=camera, type=kind, targets=p.report if p.report is not None else p.boxes)
    if kind == "sink.video":
        send_video(entry, p.frame if p.frame is not None else img, c, state)
    elif kind in ("sink.zmq", "sink.preview"):
        import zmq

        if "socket" not in state:
            sock = state["socket"] = zmq.Context.instance().socket(zmq.PUSH)
            sock.setsockopt(zmq.SNDHWM, 3)
            sock.setsockopt(zmq.SNDTIMEO, 300)
            sock.connect(entry["url"])
        if kind == "sink.preview":
            state["socket"].send(encoded(p.frame if p.frame is not None else img))
        else:
            if p.image:
                data["image"] = b64(p.image)
            state["socket"].send_json(data)
    else:
        read = kind.startswith("detect.") or kind == "logic.external"
        if kind == "logic.patrol":
            presets = [v.strip() for v in c["presets"].split(",") if v.strip()]
            if not presets:
                raise ValueError("请指定巡航预置位")
            i = state.get("next", 0)
            data["preset"] = presets[i % len(presets)]
            state["next"] = i + 1
        elif kind == "logic.zoom":
            if not p.boxes:
                return
            data.update(bbox=p.boxes[0]["bbox"], width=img.shape[1], height=img.shape[0])
        elif kind == "detect.action":
            frames = state.setdefault("frames", deque(maxlen=c["frames"]))
            frames.append(b64(encoded(cv2.resize(img, (320, 240)))))
            if len(frames) < c["frames"]:
                p.ready = False
                return
            data["frames"] = list(frames)
        elif kind.startswith("detect."):
            data["image"] = b64(encoded(img))
        elif p.image:
            data["image"] = b64(p.image)
        result = post_http(entry, data, read)
        if read:
            out = result.get("detections")
            if kind == "detect.density" and "count" in result:
                out = [box("density", [0, 0, img.shape[1], img.shape[0]], count=result["count"])]
            if not isinstance(out, list) or any(
                not isinstance(b, dict) or len(b.get("bbox", [])) != 4 for b in out
            ):
                raise ValueError("服务需返回 detections 数组及 bbox")
            p.boxes = out[:1000]
    state["sent"] = now


def output(kind, c, p, img, state, now, regions, debug):
    if kind == "logic.result":
        triggered = state.setdefault("trigger", threading.Event())
        if not debug and (
            (c["trigger"] and not triggered.is_set()) or now - state.get("sent", -1e9) < c["interval"]
        ):
            p.ready = False
            return
        rows = [dict(b) for b in p.boxes if c["full"] or b.get("report", True)]
        if not rows and not c["full"] and not p.empty_event:
            p.ready = False
            return
        triggered.clear()
        state["sent"] = now
        if c["crops"]:
            for b in rows[:32]:
                x, y, r, t = map(int, b["bbox"])
                cut = img[max(0, y) : max(0, t), max(0, x) : max(0, r)]
                if cut.size:
                    b["image"] = b64(encoded(cut, c["quality"]))
        p.report = rows
    else:
        frame = paint(img, p.boxes) if c["render"] else img.copy()
        if c["roi"]:
            for region in regions:
                cv2.polylines(
                    frame,
                    [np.int32(np.array(region) * [img.shape[1], img.shape[0]])],
                    True,
                    (70, 205, 255),
                    2,
                )
        p.frame = frame
        p.image = encoded(frame, {"低": 50, "中": 75, "高": 95}.get(c["quality"], "PNG"))


def predict(kind, path, data, c, model, detect, conf):
    if kind == "detect.general":
        from services.se5_detection import LABELS, verified
        if model in LABELS and verified(path, model):
            return detect(path, data, conf=conf, draw=False, model_key=model, iou=c.get("nms"))["detections"]
    if kind == "detect.yolo":
        return detect(path, data, conf=conf, draw=False, model_key=model, iou=c["nms"]).get("detections", [])
    import inference

    pic = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
    if kind == "detect.ocr":
        engine = ocr_engine()
        rows, _ = engine(pic)
        return [
            box("text", [*np.min(pts, 0).tolist(), *np.max(pts, 0).tolist()], text=value, score=float(score))
            | {"confidence": float(score)}
            for pts, value, score in rows or []
            if float(score) >= conf
        ]
    predictor = inference._get_model(path)
    r = predictor.predict(pic, **inference._yolo_predict_kwargs(conf=conf))[0]
    if r.probs is not None:
        if kind not in ("detect.classify", "detect.general"):
            raise ValueError("请选择匹配的模型任务")
        i = r.probs.top1
        score = float(r.probs.top1conf)
        return (
            [dict(className=r.names[i], classId=i, bbox=[0, 0, pic.shape[1], pic.shape[0]], confidence=score)]
            if score >= conf
            else []
        )
    if (
        kind == "detect.classify"
        or (kind == "detect.obb" and r.obb is None)
        or (kind == "detect.pose" and r.keypoints is None)
        or (kind == "detect.segment" and r.masks is None and len(r.boxes))
    ):
        raise ValueError("选择的权重与节点类型不匹配")
    objects = r.obb if r.obb is not None else r.boxes
    rows = []
    for j, obj in enumerate(objects):
        i = int(obj.cls[0])
        row = dict(className=r.names[i], classId=i, confidence=float(obj.conf[0]), bbox=obj.xyxy[0].tolist())
        if r.obb is not None:
            row["obb"] = obj.xyxyxyxy[0].tolist()
        if r.masks is not None:
            row["contour"] = r.masks.xy[j].tolist()
        if r.keypoints is not None:
            row["points"] = r.keypoints.data[j].tolist()
        rows.append(row)
    return rows


@lru_cache(1)
def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def tiles(crops, c):
    if not c.get("tiled"):
        return crops
    out = []
    size = int(c["tileSize"])
    stride = int(size * (1 - c["overlap"]))
    for data, x, y, sx, sy, parent in crops:
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
        h, w = frame.shape[:2]
        for t in range(0, max(1, h - size + stride), stride):
            for l in range(0, max(1, w - size + stride), stride):
                u, v = min(l, max(0, w - size)), min(t, max(0, h - size))
                if len(out) >= 64:
                    raise ValueError("每帧最多切分 64 块，请增大切分尺寸")
                out.append(
                    (encoded(frame[v : v + size, u : u + size], 95), x + u * sx, y + v * sy, sx, sy, parent)
                )
    return out


def suppress(boxes, threshold):
    keep = []
    for b in sorted(boxes, key=lambda b: b.get("confidence", 0), reverse=True):
        x, y, r, t = b["bbox"]
        for q in keep:
            if q.get("className") != b.get("className") or b.get("parentId") != q.get("parentId"):
                continue
            l, m, u, v = q["bbox"]
            inter = max(0, min(u, r) - max(x, l)) * max(0, min(t, v) - max(y, m))
            if inter > threshold * ((r - x) * (t - y) + (u - l) * (v - m) - inter):
                break
        else:
            keep.append(b)
    return keep
