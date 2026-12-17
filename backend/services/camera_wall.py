"""Camera wall API. Persist only opaque stream references and approved layout fields."""

import base64
import threading
import time
from contextlib import ExitStack

from flask import Blueprint, Response, jsonify, request
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    TooManyRequests,
)

from extensions import db
from models.camera import Camera, CameraGrouping, CameraWallPlan
from models.pipeline import AiPipelineVersion
from models.project import Project, Release
from security import current_user, has_perm, permission_required
from services import camera_stream as stream
from services import pipeline_runtime
from services.organization_auth import current_context

wall_bp = Blueprint("camera_wall", __name__, url_prefix="/wall")
_probes = threading.BoundedSemaphore(3)


def ok(data):
    return jsonify(code=0, data=data)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise BadRequest("参数格式不正确")
    return data


def access():
    user = current_user()
    if not has_perm(user, "camera:list"):
        raise Forbidden("没有机位列表权限")
    return user, current_context(user)


def projects():
    from routes.projects import project_for

    result = {}
    for p in Project.query.all():
        try:
            result[p.id] = project_for(p.id).name
        except Forbidden:
            continue
    return result


def task_catalog(user):
    """Do not expose raw session stats, URLs, events or inaccessible project metadata."""
    from routes.projects import project_for

    tasks = {}
    if has_perm(user, "ai:pipeline:query"):
        for s in pipeline_runtime.list_sessions():
            if not s["running"]:
                continue
            version = db.session.get(AiPipelineVersion, s["versionId"])
            if not version or not version.pipeline:
                continue
            dag = version.dag()
            if dag.get("projectId"):
                try:
                    project_for(dag["projectId"])
                except Forbidden:
                    continue
            models = []
            for node in dag.get("nodes", []):
                if not node["type"].startswith("detect."):
                    continue
                cfg = node.get("config", {})
                if cfg.get("releaseId"):
                    asset = db.session.get(Release, cfg["releaseId"])
                    if asset:
                        models.append(f"{asset.family} v{asset.version}")
                elif cfg.get("modelKey") or cfg.get("modelId"):
                    models.append(cfg.get("modelKey") or f"模型 #{cfg['modelId']}")
            key = "eva:" + s["runKey"]
            stamp = s.get("lastEnvelope", {}).get("ts")
            tasks[(s["cameraId"], key)] = {
                "key": key,
                "cameraId": s["cameraId"],
                "name": f"{version.pipeline.name} v{version.version}",
                "models": " / ".join(models),
                "updated": stamp,
                "fps": s["stats"].get("lastFps"),
                "stalled": bool(s.get("error") or s["stats"].get("sourceStalled")),
            }
    if has_perm(user, "ai:mtmc:list"):
        from services import mtmc_engine

        for item in mtmc_engine.list_sessions():
            if item["running"]:
                key = "mtmc:" + item["sessionId"]
                for cid in item["cameraIds"]:
                    tasks[(cid, key)] = {"key": key, "cameraId": cid, "name": "跨镜 · " + key[-8:]}
    return tasks


def owned(pid, data):
    user, org = access()
    plan = db.session.get(CameraWallPlan, pid)
    if not plan or user.id != plan.owner or (plan.project is None and plan.org != org):
        raise NotFound("方案不可用")
    if plan.project is not None and (plan.project not in projects() or not has_perm(user, "camera:edit")):
        raise Forbidden("无共享管理权限")
    if plan.revision != data.get("revision"):
        raise Conflict("方案已变化，请刷新后重试")
    return plan


def commit():
    try:
        db.session.commit()
    except StaleDataError:
        db.session.rollback()
        raise Conflict("方案已变化，请刷新后重试")


def validate_config(config, ids, tasks):
    if not isinstance(config, dict):
        raise BadRequest("缺少布局")
    layout, pages, interval = (config.get(k) for k in ("layout", "pages", "interval"))
    if type(layout) is not int or layout not in (1, 4, 6, 9, 16):
        raise BadRequest("不支持的布局")
    if type(interval) is not int or not 5 <= interval <= 3600:
        raise BadRequest("轮巡间隔须为 5 到 3600 秒")
    if not isinstance(pages, list) or not 1 <= len(pages) <= 16:
        raise BadRequest("方案须有 1 到 16 页")
    clean = []
    for page in pages:
        if not isinstance(page, list) or len(page) != layout:
            raise BadRequest("格位数与布局不一致")
        cells = []
        for cell in page:
            if cell is None:
                cells.append(None)
                continue
            if not isinstance(cell, dict):
                raise BadRequest("无效格位")
            cid, key = cell.get("id"), cell.get("overlay", "")
            if type(cid) is not int or cid not in ids:
                raise Forbidden("机位已失效或无访问权限")
            if not isinstance(key, str) or (key and (cid, key) not in tasks):
                raise Forbidden("叠加任务不可用，请重新选择或切换原画面")
            cells.append({"id": cid, "overlay": key})
        clean.append(cells)
    return {
        "layout": layout,
        "pages": clean,
        "interval": interval,
        "reconnect": config.get("reconnect") is not False,
    }


def visible_plan(plan, user, ids, tasks):
    config = dict(plan.config)

    def redact(cell):
        if not cell:
            return None
        if cell["id"] not in ids:
            return {"blocked": True}
        if cell["overlay"] and (cell["id"], cell["overlay"]) not in tasks:
            return {"id": cell["id"], "overlay": "unavailable"}
        return cell

    config["pages"] = [[redact(cell) for cell in page] for page in config["pages"]]
    return {
        "id": plan.id,
        "name": plan.name,
        "project": plan.project,
        "revision": plan.revision,
        "mine": user.id == plan.owner and (not plan.project or has_perm(user, "camera:edit")),
        "config": config,
    }


@wall_bp.get("")
@permission_required("camera:query")
def index():
    user, org = access()
    allowed, tasks = projects(), task_catalog(user)
    groups = dict(db.session.query(CameraGrouping.camera_id, CameraGrouping.path).all())
    cameras = Camera.query.order_by(Camera.name).all()
    ids = {c.id for c in cameras}
    plans = (
        CameraWallPlan.query.filter(
            db.or_(
                CameraWallPlan.project.in_(list(allowed)),
                db.and_(
                    CameraWallPlan.org == org,
                    CameraWallPlan.project.is_(None),
                    CameraWallPlan.owner == user.id,
                ),
            )
        )
        .order_by(CameraWallPlan.id.desc())
        .all()
    )
    return ok(
        {
            "projects": [{"id": k, "name": v} for k, v in allowed.items()],
            "plans": [visible_plan(p, user, ids, tasks) for p in plans],
            "tasks": list(tasks.values()),
            "cameras": [
                dict(
                    id=c.id,
                    name=c.name,
                    status=c.status,
                    type=c.source_type,
                    group=groups.get(c.id, ""),
                    **diagnose(c),
                )
                for c in cameras
            ],
        }
    )


@wall_bp.post("/plans")
@permission_required("camera:query")
def save_plan():
    user, org = access()
    data = body()
    pid, name, project = data.get("id"), data.get("name"), data.get("project")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        raise BadRequest("请填写方案名称，最多 64 字")
    if pid is not None and type(pid) is not int:
        raise BadRequest("无效方案")
    if project is not None and (
        type(project) is not int or project not in projects() or not has_perm(user, "camera:edit")
    ):
        raise Forbidden("无法共享至该项目")
    plan = owned(pid, data) if pid is not None else CameraWallPlan(owner=user.id, org=org)
    ids = {c.id for c in Camera.query.all()}
    plan.config = validate_config(data.get("config"), ids, task_catalog(user))
    plan.project, plan.name, plan.org = project, name.strip(), org
    db.session.add(plan)
    commit()
    return ok({"id": plan.id, "revision": plan.revision})


@wall_bp.delete("/plans/<int:pid>")
@permission_required("camera:query")
def remove_plan(pid):
    db.session.delete(owned(pid, body()))
    commit()
    return ok(None)


@wall_bp.put("/groups")
@permission_required("camera:edit")
def group_cameras():
    data = body()
    ids, path = data.get("ids"), data.get("path")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 1000
        or any(type(i) is not int for i in ids)
        or Camera.query.filter(Camera.id.in_(ids)).count() != len(ids)
    ):
        raise BadRequest("请选择有效机位")
    if not isinstance(path, str) or len(path) > 128:
        raise BadRequest("路径最多 128 字")
    parts = [v.strip() for v in path.strip().split("/")] if path.strip() else []
    if len(parts) > 6 or any(not v for v in parts):
        raise BadRequest("分组最多 6 层，各层不能为空")
    CameraGrouping.query.filter(CameraGrouping.camera_id.in_(ids)).delete(synchronize_session=False)
    if parts:
        db.session.add_all([CameraGrouping(camera_id=i, path="/".join(parts)) for i in ids])
    commit()
    return ok(None)


def source_args(cam):
    if not cam.source:
        raise ValueError("未配置")
    return cam.id, cam.source_type, stream._resolve_source(cam), cam.resolution, cam.fps


def diagnose(cam, probe=False):
    if cam.status != "0":
        return {"state": "停用"}
    try:
        args = source_args(cam)
    except (ValueError, FileNotFoundError):
        return {"state": "源不可用", "fault": "请检查视频文件或来源配置"}
    started = time.monotonic()
    if probe:
        hub = stream.ensure_shared_hub(*args)
        frames = hub.subscribe_raw(cancelled=lambda: time.monotonic() - started >= 7)
        try:
            frame = next(frames, None)
            with hub._cond:
                if frame and hub.received and time.time() - hub.received[-1] > 3:
                    frame = None
            if not frame:
                return {"state": "无画面", "fault": hub.fault or "7 秒内无新鲜帧，请检查网络和编码"}
            result = snapshot(hub)
            result["clients"] = max(0, result["clients"] - 1)
            result["firstMs"] = round((time.monotonic() - started) * 1000)
            return result
        finally:
            frames.close()
    with stream._hubs_lock:
        hub = stream._hubs.get(stream._hub_key(*args))
    return snapshot(hub) if hub else {"state": "未订阅", "clients": 0}


def snapshot(hub):
    with hub._cond:
        stamps = list(hub.received)
        age = max(0, time.time() - stamps[-1]) if stamps else None
        recent = [t for t in stamps if stamps[-1] - t <= 5]
        fps = round((len(recent) - 1) / max(0.001, recent[-1] - recent[0]), 1) if len(recent) > 1 else None
        state = (
            "未订阅"
            if not hub.clients
            else "中断"
            if hub.fault
            else "等待首帧"
            if age is None or not hub.latest
            else "停滞"
            if age > 3
            else "有画面"
        )
        return {
            "state": state,
            "ageMs": round(age * 1000) if age is not None else None,
            "lastFrame": stamps[-1] if stamps else None,
            "fps": fps if state == "有画面" else None,
            "clients": hub.clients,
            "retries": hub.failures,
            "fault": hub.fault,
        }


@wall_bp.post("/probe/<int:cid>")
@permission_required("camera:query")
def probe_camera(cid):
    access()
    cam = Camera.query.get_or_404(cid)
    if not _probes.acquire(blocking=False):
        raise TooManyRequests("诊断并发已满，请稍后重试")
    try:
        return ok(diagnose(cam, True))
    finally:
        _probes.release()


@wall_bp.errorhandler(Conflict)
@wall_bp.errorhandler(TooManyRequests)
@wall_bp.errorhandler(NotFound)
def wall_error(exc):
    return jsonify(code=exc.code, message=exc.description), exc.code


def multiplex(sources):
    """One HTTP/1.1 connection for large grids. Sample latest frames without queueing."""
    with ExitStack() as leases:
        readers = {}
        for index, (kind, target) in sources.items():
            if kind == "raw":
                hub = stream.ensure_shared_hub(*target)
                leases.enter_context(hub.lease())
                readers[index] = hub.get_latest
            else:
                readers[index] = lambda obj=target: (
                    obj.overlay_jpeg,
                    getattr(obj, "frame_seq", id(obj.overlay_jpeg)),
                )
        previous = {}
        heartbeat = 0
        while True:
            start = time.monotonic()
            for index, read in readers.items():
                jpeg, seq = read()
                if jpeg and previous.get(index) != seq:
                    previous[index] = seq
                    yield str(index).encode() + b":" + base64.b64encode(jpeg) + b"\n"
            if start - heartbeat >= 2:
                yield b"\n"
                heartbeat = start
            time.sleep(max(0, 0.2 - (time.monotonic() - start)))


@wall_bp.post("/grid")
@permission_required("camera:query")
def grid():
    user, _ = access()
    cells = body().get("cells")
    if not isinstance(cells, list) or not 1 <= len(cells) <= 16:
        raise BadRequest("无效的分屏数")
    cameras = {c.id: c for c in Camera.query.filter_by(status="0")}
    tasks = task_catalog(user)
    validate_config({"layout": len(cells), "interval": 30, "pages": [cells]}, cameras, tasks)
    sources = {}
    for index, cell in enumerate(cells):
        if not cell:
            continue
        cid, key = cell["id"], cell.get("overlay")
        if not key:
            try:
                sources[index] = ("raw", source_args(cameras[cid]))
            except (FileNotFoundError, ValueError):
                continue
        elif key.startswith("eva:"):
            session = pipeline_runtime.get_session(key[4:])
            if session:
                sources[index] = ("eva", session)
        else:
            from services import mtmc_engine

            session = mtmc_engine.get_session(key[5:])
            if session and cid in session.cams:
                sources[index] = ("mtmc", session.cams[cid])
    if not sources:
        raise BadRequest("无可用画面")
    return Response(
        multiplex(sources),
        mimetype="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
