"""Ephemeral, owner-scoped template tests. No runtime registration, alert writes or output sinks."""

from __future__ import annotations

import secrets
import threading
import time
from base64 import b64encode
from contextlib import contextmanager
from functools import lru_cache

import cv2
import numpy as np
from flask import current_app
from werkzeug.exceptions import Conflict, Forbidden, NotFound, TooManyRequests

from extensions import db
from models.camera import Camera
from security import current_user, has_perm
from services import eva_geometry, eva_review, pipeline_runtime as rt
from services.camera_stream import ensure_shared_hub
from services.eva_catalog import REMOTE
from services.pipeline_schema import parse_dag_json, validate_dag
from services.project_deploy import pinned
from services.releases import require

IDLE_SECONDS = 60
MAX_BYTES = 12 * 1024 * 1024
_sessions = {}
_lock = threading.Lock()
_reaper = None


def _owner():
    from services.organization_auth import current_context

    user = current_user()
    return user.id, current_context(user)


def _camera(cid):
    if not has_perm(current_user(), "camera:query"):
        raise Forbidden("没有摄像头访问权限")
    camera = db.session.get(Camera, cid)
    if not camera or camera.status != "0" or not camera.source:
        raise ValueError("摄像头不存在、未配置或已停用")
    return camera


def _decode(raw, mode=cv2.IMREAD_COLOR):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("请提供 12 MB 以内的有效图片")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), mode)
    if img is None or img.shape[0] * img.shape[1] > 40000000:
        raise ValueError("图片无效或尺寸过大")
    return img


@lru_cache(maxsize=2)
def _image_session(path, digest, labels):
    """Cache only CPU inference, never a permission decision or customer image."""
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    try:
        session = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
        x, = session.get_inputs()
        y, = session.get_outputs()
        if (x.shape != [1, 3, 640, 640] or y.shape != [1, 4 + len(labels), 8400]
                or x.type != y.type or x.type != "tensor(float)"):
            raise ValueError
    except Exception as exc:
        raise ValueError("预览模型和已验证的检测构建不一致，请检查模型版本") from exc
    return session


def _image_detector(pid, norm, models, fallback):
    """Only pinned P4 detection exports have this decoder and label order.
    Resolve in the request thread before the graph runs its nodes in parallel.
    """
    from models.project import BuildRun
    from services import se5_detection
    pins = {}
    for key, (path, model) in models.items():
        node = norm["nodes"][key]
        if node["type"] != "detect.yolo" or not path.lower().endswith(".onnx") or model in se5_detection.LABELS:
            continue
        asset = require(pid, node["config"]["releaseId"], kind="model")
        pins[asset.id] = (path, asset.digest)
    if not pins:
        return fallback
    contracts = {}
    for run in BuildRun.query.filter_by(project=pid, state="ready").order_by(BuildRun.id):
        proof = run.evidence
        pin = pins.get(proof.get("release"))
        if pin and proof.get("onnx") == pin[1] and proof.get("decoder") == "yolo11-xywh":
            contracts[pin[0]] = (pin[1], tuple(run.plan["data"]["classes"]))

    def detect(path, data, *, conf, draw, model_key, iou):
        if draw or path not in contracts:
            return fallback(path, data, conf=conf, draw=draw, model_key=model_key, iou=iou)
        digest, labels = contracts[path]
        session = _image_session(path, digest, labels)
        rows = se5_detection._predict(session, _decode(data), conf, .7 if iou is None else iou,
                                      input_name=session.get_inputs()[0].name)
        for row in rows:
            row.update(className=labels[row["classId"]], confidence=round(row["confidence"], 4),
                       bbox=[round(v, 1) for v in row["bbox"]])
        return dict(detections=rows)

    return detect


class Preview:
    def __init__(self, raw_dag, mode, camera_id=None):
        from routes.projects import project_for

        self.mode = mode
        self.camera_id = None
        self.source = None
        if mode == "camera":
            if type(camera_id) is not int or camera_id < 1:
                raise ValueError("请选择已配置的摄像头")
            self.camera_id = camera_id
            cam = _camera(camera_id)
            self.source = (cam.source_type, rt.camera_source(cam), cam.resolution, cam.fps)

        dag = parse_dag_json(raw_dag)
        norm = validate_dag(dag, phase=3)
        if norm["mode"] != "classic":
            raise ValueError("跨镜流程需要多路同步输入，暂不支持单路测试")
        self.pid = dag.get("projectId")
        if self.pid is not None and (type(self.pid) is not int or self.pid < 1):
            raise ValueError("项目编号无效")
        models = pinned(project_for(self.pid).id, norm, False) if self.pid else None
        self.owner = _owner()
        self.frames = None
        self.stopped = threading.Event()
        self.busy = False
        self.last = time.monotonic()
        self.position = -1
        self.graph = rt.prepare_graph(current_app._get_current_object(), norm, models)
        self.session = rt.PipelineSession(
            "preview", 0, None, self.camera_id or 0, norm, "", None, graph=self.graph, trial=True
        )

    def close(self):
        self.stopped.set()
        try:
            if self.frames:
                self.frames.close()
        finally:
            self.graph.close()

    def check_access(self):
        from routes.projects import project_for

        if self.pid:
            project_for(self.pid)
            for key in self.graph.models:
                require(self.pid, self.graph.norm["nodes"][key]["config"]["releaseId"], kind="model")

    def camera_frame(self):
        cam = _camera(self.camera_id)
        if self.source != (cam.source_type, rt.camera_source(cam), cam.resolution, cam.fps):
            raise ValueError("摄像头配置已更新，请重新测试")
        self.deadline = time.monotonic() + 10
        if self.frames is None:
            hub = ensure_shared_hub(self.camera_id, *self.source)
            self.frames = hub.subscribe_raw(
                cancelled=lambda: self.stopped.is_set() or time.monotonic() >= self.deadline
            )
        frame = next(self.frames, None)
        if not frame:
            raise ValueError("未收到摄像头画面，请检查视频源后重试")
        return frame[0]

    def process(self, key, upload=None, position=None, reference=None):
        from inference import detect_image

        graph = self.graph
        norm = graph.norm
        if not isinstance(key, str) or key not in norm["nodes"]:
            raise ValueError("请选择要查看的输出节点")
        if self.mode == "video":
            try:
                seconds = float(position)
            except (TypeError, ValueError) as exc:
                raise ValueError("视频时间无效") from exc
            if not 0 <= seconds <= 86400 or seconds <= self.position:
                raise ValueError("视频时间必须递增，请重新测试")
            self.position = seconds
        if self.mode == "camera":
            raw = self.camera_frame()
        elif upload is not None:
            raw = upload.read(MAX_BYTES + 1)
        else:
            raise ValueError("缺少测试画面")
        img = _decode(raw)
        if reference is not None:
            ref = _decode(reference.read(MAX_BYTES + 1), cv2.IMREAD_GRAYSCALE)
            if ref.shape != img.shape[:2]:
                raise ValueError("参考图与测试图需尺寸相同")
            for nid, node in norm["nodes"].items():
                if node["type"] in ("detect.diff", "detect.change", "logic.pixels"):
                    graph.state[nid]["baseline"] = ref
                    graph.state[nid]["hits"] = node["config"].get("hits", 1) - 1
        start = time.monotonic()
        now = self.session.created_at + self.position if self.mode == "video" else time.time()
        self.session.frame_seq += 1
        detect = detect_image
        if self.mode == "image" and getattr(self, "pid", None) and current_app.config.get("EDGE_P4_PREVIEW"):
            detect = _image_detector(self.pid, norm, graph.models, detect_image)
        rt._tick(self.session, raw, img, now, detect, debug=True)
        packet = graph.outputs[key]
        for nid, node in norm["nodes"].items():
            kind = node["type"]
            if kind in REMOTE and kind.startswith("detect."):
                raise ValueError("外部推理服务在调试状态下停用，请改用本地模型")
            if kind in {"logic.alert", "logic.vlm_gate", "sink.webhook", "sink.mqtt", "sink.db"}:
                graph.metrics[nid]["skipped"] = "测试不执行告警、云端复核和外发"
        jpg = packet.image or (packet.crops[0][0] if packet.crops else None)
        kind = norm["nodes"][key]["type"]
        renderer = eva_review if kind in eva_review.PORTS else eva_geometry
        rendered = renderer.preview(kind, packet, img)
        if rendered is not None:
            jpg = cv2.imencode(".jpg", rendered)[1].tobytes()
        if not jpg:
            cfg = norm["nodes"][key]["config"]
            out = rt._draw_overlay(
                packet.frame if packet.frame is not None else img,
                packet.boxes,
                region=cfg.get("region"),
                draw_region=cfg.get("show", True),
            )
            jpg = cv2.imencode(".jpg", out)[1].tobytes()
        # A single still cannot cross a boundary or establish a duration. Show
        # the candidates for inspection without turning them into event hits.
        candidate_view = False
        if self.mode == "image" and norm["nodes"][key]["type"] == "output.image":
            parents = norm["parents"]
            step = key
            while len(parents[step]) == 1:
                step = parents[step][0]
                node = norm["nodes"][step]
                if node["type"] in ("logic.zone_enter", "logic.zone_dwell") and len(parents[step]) == 1:
                    upstream = graph.outputs[parents[step][0]]
                    overlay = rt._draw_overlay(upstream.frame if upstream.frame is not None else img,
                                               upstream.boxes, region=node["config"]["region"], draw_region=True)
                    jpg = cv2.imencode(".jpg", overlay)[1].tobytes()
                    candidate_view = True
                    break
                if node["type"] != "logic.result":
                    break
        return {
            "candidateView": candidate_view,
            "image": b64encode(jpg).decode(),
            "mime": "image/png" if jpg.startswith(b"\x89PNG") else "image/jpeg",
            "nodes": graph.metrics,
            "boxes": packet.boxes,
            "width": int(img.shape[1]), "height": int(img.shape[0]),
            "report": packet.report,
            "ready": packet.ready,
            "frame": self.session.frame_seq,
            "ms": round((time.monotonic() - start) * 1000, 1),
        }


def _schedule():
    global _reaper
    if _sessions and _reaper is None:
        _reaper = threading.Timer(10, _expire)
        _reaper.daemon = True
        _reaper.start()


def _expire():
    global _reaper
    with _lock:
        _reaper = None
        expired = [
            _sessions.pop(key)
            for key, item in list(_sessions.items())
            if not item.busy and time.monotonic() - item.last >= IDLE_SECONDS
        ]
        _schedule()
    for item in expired:
        item.close()


def start(data):
    if not isinstance(data, dict) or data.get("mode") not in ("camera", "webcam", "video"):
        raise ValueError("请选择有效的测试方式")
    item = Preview(data.get("dag"), data["mode"], data.get("cameraId"))
    with _lock:
        if len(_sessions) >= 12 or sum(t.owner == item.owner for t in _sessions.values()) >= 3:
            item.close()
            raise TooManyRequests("测试会话过多，请先关闭其他测试窗口")
        key = secrets.token_urlsafe(24)
        _sessions[key] = item
        _schedule()
        return key


def stop(key):
    owner = _owner()
    with _lock:
        item = _sessions.get(key)
        if not item or item.owner != owner:
            return
        _sessions.pop(key)
        item.stopped.set()
        if item.busy:
            return
    item.close()


@contextmanager
def acquire(key):
    owner = _owner()
    with _lock:
        item = _sessions.get(key)
        if not item or item.owner != owner:
            raise NotFound("测试已结束或超时，请重新开始")
        if item.busy:
            raise Conflict("上一帧仍在处理中")
        item.busy = True
    try:
        item.check_access()
        yield item
    except Exception:
        item.stopped.set()
        raise
    finally:
        with _lock:
            item.last = time.monotonic()
            item.busy = False
            close = item.stopped.is_set()
            if close:
                _sessions.pop(key, None)
        if close:
            item.close()
