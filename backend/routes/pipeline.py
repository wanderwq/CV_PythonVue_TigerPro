"""边缘 AI 视频分析流水线 API（Phase 0 骨架）。"""
from __future__ import annotations

import json
from datetime import datetime

from flask import Blueprint, Response, current_app, jsonify, request
from flask_jwt_extended import get_jwt_identity

from services import tenant_scope
from extensions import db
from services.eva_catalog import MODELS
from services import application_templates as presets
from models.pipeline import AiApplicationInfo, AiPipeline, AiPipelineRun, AiPipelineVersion
from werkzeug.exceptions import Forbidden
from services import customer_policy
from security import permission_required
from services import pipeline_preview, pipeline_runtime
from services.pipeline_schema import (
    NODE_TYPES,
    PHASE0_EXECUTABLE,
    PHASE1_EXECUTABLE,
    PHASE2_EXECUTABLE,
    PHASE3_EXECUTABLE,
    build_template,
    dag_required_phase,
    list_templates,
    parse_dag_json,
    validate_dag,
)

pipeline_bp = Blueprint("pipeline", __name__, url_prefix="/api/ai/pipeline")


def _project_id(pl):
    v = AiPipelineVersion.query.filter_by(pipeline_id=pl.id, version=pl.current_version).first()
    return v.dag().get("projectId") if v else None


def _check_access(pl):
    from routes.projects import project_for

    pid = _project_id(pl)
    if customer_policy.profile() and not pid:
        raise Forbidden("该应用未归属企业项目")
    if pid:
        project_for(pid)
    return pid


def _visible_pipelines():
    from werkzeug.exceptions import Forbidden

    visible = []
    for pl in AiPipeline.query.all():
        try:
            _check_access(pl)
        except Forbidden:
            continue
        visible.append(pl.id)
    return visible


def _check_run_access(live):
    if live:
        _check_access(AiPipeline.query.get_or_404(live.pipeline_id))


def _visible_sessions():
    allowed = set(_visible_pipelines())
    return [s for s in pipeline_runtime.list_sessions() if s["pipelineId"] in allowed]


def _project_dag(dag):
    from routes.projects import project_for
    from services.releases import require

    pid = dag.get("projectId")
    if customer_policy.profile() and not pid:
        raise Forbidden("请先选择项目")
    if pid is not None and (type(pid) is not int or pid < 1):
        raise ValueError("项目编号无效")
    if pid:
        project_for(pid)
    for node in dag["nodes"]:
        if node["type"] not in MODELS:
            continue
        cfg = node.get("config", {})
        if pid:
            if not cfg.get("releaseId"):
                raise ValueError("项目应用需要为每个检测节点绑定模型版本")
            require(pid, cfg["releaseId"], kind="model")
        elif cfg.get("releaseId"):
            raise ValueError("请先选择所属项目")
        elif not cfg.get("modelId") and not cfg.get("modelKey"):
            raise ValueError("请为检测节点选择模型")


def _uid():
    try:
        return int(get_jwt_identity())
    except (TypeError, ValueError):
        return None


def _phase_for_dag(dag: dict, explicit=None) -> int:
    if explicit is not None and explicit != "":
        return max(0, int(explicit))
    return max(1, dag_required_phase(dag))


@pipeline_bp.get("/node-types")
@permission_required("ai:pipeline:query")
def node_types():
    rows = []
    for k, meta in NODE_TYPES.items():
        rows.append({
            "type": k,
            **meta,
            "phase0": k in PHASE0_EXECUTABLE,
            "phase1": k in PHASE1_EXECUTABLE,
            "phase2": k in PHASE2_EXECUTABLE,
            "phase3": k in PHASE3_EXECUTABLE,
        })
    from services.eva_catalog import CATALOG

    order = {t: i for i, t in enumerate(CATALOG)}
    rows.sort(key=lambda item: order.get(item["type"], len(order)))
    return jsonify(code=0, data={
        "rows": rows,
        "phase0Executable": sorted(PHASE0_EXECUTABLE),
        "phase1Executable": sorted(PHASE1_EXECUTABLE),
        "phase2Executable": sorted(PHASE2_EXECUTABLE),
        "phase3Executable": sorted(PHASE3_EXECUTABLE),
    })


@pipeline_bp.get("/templates")
@permission_required("ai:pipeline:query")
def templates():
    return jsonify(code=0, data={"rows": list_templates()})


@pipeline_bp.get("/templates/<tid>")
@permission_required("ai:pipeline:query")
def get_template(tid):
    try:
        dag = build_template(
            tid,
            cameraId=int(request.args.get("cameraId") or 1),
            modelKey=(request.args.get("modelKey") or "yolo26n").strip(),
            conf=float(request.args.get("conf") or 0.35),
            webhookUrl=(request.args.get("webhookUrl") or "").strip(),
            mqttTopic=(request.args.get("mqttTopic") or "").strip(),
            vlmPrompt=(request.args.get("vlmPrompt") or "").strip(),
            cameraIds=(request.args.get("cameraIds") or "").strip() or None,
            cameraId2=int(request.args.get("cameraId2") or 2),
            persistEvents=request.args.get("persistEvents", "1") not in ("0", "false", "False"),
        )
        validate_dag(dag, phase=_phase_for_dag(dag))
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    return jsonify(code=0, data=dag)


@pipeline_bp.get("/example-dag")
@permission_required("ai:pipeline:query")
def example_dag():
    camera_id = int(request.args.get("cameraId") or 1)
    model_key = (request.args.get("modelKey") or "yolo26n").strip()
    tpl = (request.args.get("template") or "tpl_rtsp_yolo_overlay").strip()
    try:
        dag = build_template(
            tpl,
            cameraId=camera_id,
            modelKey=model_key,
            mqttTopic=(request.args.get("mqttTopic") or "").strip(),
        )
        validate_dag(dag, phase=_phase_for_dag(dag))
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    return jsonify(code=0, data=dag)


@pipeline_bp.post("/validate")
@permission_required("ai:pipeline:query")
def validate():
    data = request.get_json(silent=True) or {}
    try:
        dag = parse_dag_json(data.get("dag") if "dag" in data else data)
        phase = 0 if data.get("phase0Only") else _phase_for_dag(dag, data.get("phase"))
        norm = validate_dag(dag, phase=phase)
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    return jsonify(code=0, data={
        "ok": True,
        "sourceId": norm["sourceId"],
        "cameraId": norm["cameraId"],
        "order": norm["order"],
        "phase": norm.get("phase", phase),
        "mqttIds": norm.get("mqttIds") or [],
        "vlmGateIds": norm.get("vlmGateIds") or [],
        "mtmcIds": norm.get("mtmcIds") or [],
        "mode": norm.get("mode"),
    })


@pipeline_bp.get("/metrics")
@permission_required("ai:pipeline:query")
def pipeline_metrics():
    """独立指标：live 会话 + 近期 run 历史快照。"""
    live = _visible_sessions()
    pids = {int(s["pipelineId"]) for s in live if s.get("pipelineId") is not None}
    name_map: dict[int, str] = {}
    if pids:
        for pl in AiPipeline.query.filter(AiPipeline.id.in_(pids)).all():
            name_map[int(pl.id)] = (pl.name or "").strip() or f"流水线{pl.id}"

    # 标题规则：任务名#流水线ID；同 ID 多路并发时追加序号 → 安防检测告警#2、安防检测告警#2-2
    by_pid: dict[int, list] = {}
    ordered = sorted(live, key=lambda x: float(x.get("createdAt") or 0))
    for s in ordered:
        pid = s.get("pipelineId")
        if pid is None:
            continue
        by_pid.setdefault(int(pid), []).append(s)

    title_by_run: dict[str, str] = {}
    name_by_run: dict[str, str] = {}
    for pid, items in by_pid.items():
        name = name_map.get(pid) or "流水线"
        for i, s in enumerate(items, start=1):
            rk = s.get("runKey")
            if not rk:
                continue
            name_by_run[rk] = name
            title_by_run[rk] = f"{name}#{pid}" if len(items) == 1 else f"{name}#{pid}-{i}"

    for s in live:
        rk = s.get("runKey")
        if rk in name_by_run:
            continue
        # 无 pipelineId 的会话（极少）
        name = "MTMC复合" if (s.get("mode") == "mtmc" or (s.get("stats") or {}).get("mode") == "mtmc") else "流水线"
        name_by_run[rk] = name
        title_by_run[rk] = f"{name}#1"

    enriched = []
    for s in live:
        d = dict(s)
        rk = d.get("runKey")
        d["pipelineName"] = name_by_run.get(rk) or "流水线"
        d["displayTitle"] = title_by_run.get(rk) or f"{d['pipelineName']}#{d.get('pipelineId') or 1}"
        d["mode"] = d.get("mode") or (d.get("stats") or {}).get("mode") or "classic"
        enriched.append(d)

    history_rows = (
        AiPipelineRun.query.filter(AiPipelineRun.pipeline_id.in_(_visible_pipelines()))
        .order_by(AiPipelineRun.id.desc())
        .limit(50)
        .all()
    )
    history = []
    for r in history_rows:
        d = r.to_dict()
        pl_name = None
        if r.pipeline_id:
            pl = AiPipeline.query.get(r.pipeline_id)
            pl_name = (pl.name if pl else None) or None
        history.append({
            "runKey": d.get("runKey"),
            "pipelineId": d.get("pipelineId"),
            "pipelineName": pl_name,
            "displayTitle": f"{pl_name}#{d.get('pipelineId')}" if pl_name else f"流水线#{d.get('pipelineId')}",
            "cameraId": d.get("cameraId"),
            "state": d.get("state"),
            "startedAt": d.get("startedAt"),
            "stoppedAt": d.get("stoppedAt"),
            "metrics": d.get("metrics") or {},
            "errorMessage": d.get("errorMessage"),
        })
    running = sum(1 for s in enriched if s.get("running"))
    stalled = sum(1 for s in enriched if (s.get("stats") or {}).get("sourceStalled"))
    alerts = sum(int((s.get("stats") or {}).get("alerts") or 0) for s in enriched)
    return jsonify(code=0, data={
        "live": enriched,
        "history": history,
        "summary": {
            "running": running,
            "stalled": stalled,
            "liveAlerts": alerts,
            "historyCount": len(history),
        },
    })


@pipeline_bp.get("/application-templates")
@permission_required("ai:pipeline:edit")
def application_templates():
    from security import current_user, has_perm

    examples = {}
    if has_perm(current_user(), "ai:model:list"):
        from models import AiModel
        from services import workshop

        keys = [item["example"] for item in presets.RECIPES.values() if item["example"]]
        for model in AiModel.query.filter(AiModel.model_key.in_(keys), AiModel.status == "0"):
            if workshop.read(current_app.config["UPLOAD_FOLDER"], model):
                examples[model.model_key] = model.id
    return jsonify(code=0, data=dict(chips=presets.CHIPS, categories=presets.CATEGORIES,
                                     rows=list(presets.catalog(examples))))


@pipeline_bp.post("/applications/intent")
@permission_required("ai:pipeline:edit")
def application_intent():
    from services.smart_application import parse

    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict):
            raise ValueError("缺少需求描述")
        return jsonify(code=0, data=parse(data.get("text"), data.get("cloud") is True))
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400


@pipeline_bp.post("/applications")
@permission_required("ai:pipeline:edit")
def create_application():
    from routes.projects import project_for

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(code=400, message="缺少应用信息"), 400
    name, chip, tid = data.get("name"), data.get("chip"), data.get("templateId")
    project_id = data.get("projectId")
    if customer_policy.profile() and not project_id:
        raise Forbidden("请先选择项目")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 128:
        return jsonify(code=400, message="应用名称须为 1 到 128 字"), 400
    if chip not in presets.CHIPS:
        return jsonify(code=400, message="请选择芯片类型"), 400
    if project_id is not None:
        if type(project_id) is not int or project_id < 1:
            return jsonify(code=400, message="项目编号无效"), 400
        project_for(project_id)
    try:
        if tid == "smart":
            from services.smart_application import build
            dag = build(name.strip(), project_id, data.get("condition"))
        else:
            dag = presets.build_draft(tid, name.strip(), project_id)
        validate_dag(dag, phase=3)
        if data.get("previewOnly") is True:
            return jsonify(code=0, data=dag)
        cover = presets.decode_cover(data.get("cover"))
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400
    app = AiPipeline(name=name.strip(), current_version=0, create_by=_uid())
    if project_id and current_app.config.get("EDGE_P5_PREVIEW"):
        app.work_org = project_for(project_id).org
    app.application = AiApplicationInfo(chip=chip, template_id=tid, cover=cover, has_cover=bool(cover))
    app.versions.append(AiPipelineVersion(version=0, dag_json=json.dumps(dag, ensure_ascii=False), remark="待配置"))
    db.session.add(app)
    db.session.commit()
    return jsonify(code=0, data=app.to_dict())


@pipeline_bp.get("/<int:pid>/cover")
@permission_required("ai:pipeline:query")
def application_cover(pid):
    app = AiPipeline.query.get_or_404(pid)
    _check_access(app)
    if not app.application or not app.application.has_cover:
        return jsonify(code=404, message="暂无封面"), 404
    return app.application.cover, 200, {"Content-Type": "image/jpeg", "Cache-Control": "private, no-store",
                                        "X-Content-Type-Options": "nosniff"}


@pipeline_bp.get("/applications")
@permission_required("ai:pipeline:list")
def application_catalog():
    """Latest edited version and live instances. Never include a DAG, stream URL or event payload."""
    from werkzeug.exceptions import Forbidden

    from models.camera import Camera
    from models.project import Binding, Project
    from routes.projects import project_for
    from security import current_user, has_perm

    user = current_user()
    if not has_perm(user, "ai:pipeline:query"):
        return jsonify(code=403, message="缺少应用查询权限"), 403
    projects = {}
    for project in Project.query.order_by(Project.id.desc()).all():
        try:
            project_for(project.id)
        except Forbidden:
            continue
        projects[project.id] = dict(
            id=project.id, name=project.name, manage=user.is_admin or user.id == project.owner or bool(customer_policy.profile(user))
        )
    version = AiPipelineVersion
    current = (
        db.session.query(AiPipeline, version.id, version.dag_json)
        .join(version, (AiPipeline.id == version.pipeline_id) & (AiPipeline.current_version == version.version))
        .order_by(AiPipeline.update_time.desc(), AiPipeline.id.desc())
    )
    rows = {}
    for app, vid, raw in current:
        dag = json.loads(raw)
        pid = dag.get("projectId")
        if (pid or customer_policy.profile()) and pid not in projects:
            continue
        nodes = dag.get("nodes") or []
        tid = app.application.template_id if app.application else None
        recipe = presets.TEMPLATES.get(tid)
        rows[app.id] = dict(
            templateName=presets.RECIPES[recipe[0]]["name"] if recipe else
                {"smart": "智能创建", "packing": "包装齐套 SOP"}.get(tid),
            **app.to_dict(),
            projectId=pid,
            versionId=vid,
            nodeCount=len(nodes),
            modelCount=sum(n["type"].startswith("detect.") for n in nodes),
            imageOnly=any(n["type"] == "source.image" for n in nodes),
            instances=[],
        )
    if not rows:
        return jsonify(code=0, data=dict(rows=list(rows.values()), projects=list(projects.values())))

    # Bindings survive process restarts. A saved key alone is not evidence of a live camera.
    live = {s["runKey"]: s for s in pipeline_runtime.list_sessions() if s["running"] and s["pipelineId"] in rows}
    refs = {}
    for binding in Binding.query.filter(Binding.pipeline.in_(list(rows))).all():
        for slot in ("active", "candidate"):
            ref = getattr(binding, slot)
            if ref:
                refs[ref["key"]] = (
                    binding.pipeline, binding.camera, ref["version"], slot == "candidate", binding.id
                )
    for key, s in live.items():
        refs.setdefault(key, (s["pipelineId"], s["cameraId"], s["versionId"], s["trial"], s["bindingId"]))
    if refs:
        ids = {r[2] for r in refs.values()}
        versions = dict(db.session.query(version.id, version.version).filter(version.id.in_(ids)).all())
        names = {}
        if has_perm(user, "camera:list"):
            cameras = {r[1] for r in refs.values()}
            names = dict(db.session.query(Camera.id, Camera.name).filter(Camera.id.in_(cameras)).all())
        for key, (app_id, camera, vid, trial, binding_id) in refs.items():
            s = live.get(key, {})
            stats = s.get("stats", {})
            rows[app_id]["instances"].append(dict(
                runKey=key, version=versions.get(vid), cameraId=camera, cameraName=names.get(camera),
                trial=trial, bindingId=binding_id, running=bool(s),
                stalled=bool(stats.get("sourceStalled") or s.get("error")),
                fps=stats.get("lastFps"), frames=stats.get("frames", 0), alerts=stats.get("alerts", 0),
            ))
    return jsonify(code=0, data=dict(rows=list(rows.values()), projects=list(projects.values())))


def _serialized(fn):
    """Serialize app state transitions with project trial and publication."""
    from functools import wraps
    from services.project_deploy import lock

    @wraps(fn)
    def wrapped(*args, **kwargs):
        with lock:
            return fn(*args, **kwargs)

    return wrapped


def _in_use(pid):
    from models.project import Binding

    return any(s["pipelineId"] == pid and s["running"] for s in pipeline_runtime.list_sessions()) or any(
        b.active or b.candidate for b in Binding.query.filter_by(pipeline=pid)
    )


@pipeline_bp.get("")
@permission_required("ai:pipeline:list")
def list_pipelines():
    page = max(1, int(request.args.get("pageNum") or 1))
    size = min(100, max(1, int(request.args.get("pageSize") or 20)))
    visible = _visible_pipelines()
    q = AiPipeline.query.filter(AiPipeline.id.in_(visible)).order_by(AiPipeline.id.desc())
    total = q.count()
    rows = q.offset((page - 1) * size).limit(size).all()
    return jsonify(code=0, data={"rows": [r.to_dict() for r in rows], "total": total})


@pipeline_bp.post("")
@permission_required("ai:pipeline:edit")
def create_pipeline():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name or len(name) > 128:
        return jsonify(code=400, message="应用名称须为 1 到 128 字"), 400
    try:
        dag = parse_dag_json(data.get("dag"))
        validate_dag(dag, phase=_phase_for_dag(dag, data.get("phase")))
        _project_dag(dag)
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400

    pl = AiPipeline(
        name=name,
        description=(data.get("description") or "")[:500] or None,
        status="0",
        current_version=1,
        create_by=_uid(),
    )
    if dag.get("projectId") and current_app.config.get("EDGE_P5_PREVIEW"):
        from routes.projects import project_for
        pl.work_org = project_for(dag["projectId"]).org
    if data.get("copyFrom"):
        if type(data["copyFrom"]) is not int:
            return jsonify(code=400, message="来源应用无效"), 400
        original = AiPipeline.query.get_or_404(data["copyFrom"])
        if _check_access(original) != dag.get("projectId"):
            return jsonify(code=400, message="只能在原项目复制应用"), 400
        info = original.application
        if info:
            pl.application = AiApplicationInfo(chip=info.chip, template_id=info.template_id,
                                               has_cover=info.has_cover, cover=info.cover)
    db.session.add(pl)
    db.session.flush()
    ver = AiPipelineVersion(
        pipeline_id=pl.id,
        version=1,
        dag_json=json.dumps(dag, ensure_ascii=False),
        remark=(data.get("remark") or "v1")[:255],
    )
    db.session.add(ver)
    if data.get("copyFrom") and original.current_version:
        from services.publications import inherit_fields
        inherit_fields(original.versions.filter_by(version=original.current_version).first(),
                       ver, original, data.get("sourceVersion"))
    db.session.commit()
    return jsonify(code=0, message="已创建", data=pl.to_dict(with_dag=True))


@pipeline_bp.get("/<int:pid>")
@permission_required("ai:pipeline:query")
def get_pipeline(pid):
    pl = AiPipeline.query.get(pid)
    if not pl:
        return jsonify(code=404, message="流水线不存在"), 404
    _check_access(pl)
    return jsonify(code=0, data=pl.to_dict(with_dag=True))


@pipeline_bp.put("/<int:pid>")
@permission_required("ai:pipeline:edit")
@_serialized
def update_pipeline(pid):
    pl = AiPipeline.query.get(pid)
    if not pl:
        return jsonify(code=404, message="流水线不存在"), 404
    project_id = _check_access(pl)
    data = request.get_json(silent=True) or {}
    if "name" in data:
        name = str(data.get("name") or "").strip()
        if not name or len(name) > 128:
            return jsonify(code=400, message="应用名称须为 1 到 128 字"), 400
        pl.name = name
    if "description" in data:
        pl.description = (data.get("description") or "")[:500] or None
    if "status" in data:
        if project_id:
            from routes.projects import project_for

            project_for(project_id, True)
        if str(data["status"]) not in ("0", "1"):
            return jsonify(code=400, message="应用状态无效"), 400
        if str(data["status"]) == "1" and _in_use(pid):
            return jsonify(code=400, message="请先停止正式实例并结束试运行"), 400
        pl.status = str(data.get("status"))

    if "dag" in data:
        try:
            dag = parse_dag_json(data.get("dag"))
            validate_dag(dag, phase=_phase_for_dag(dag, data.get("phase")))
            _project_dag(dag)
            if dag.get("projectId") != _project_id(pl):
                raise ValueError("请另存为新应用，不能切换归属项目")
        except ValueError as e:
            return jsonify(code=400, message=str(e)), 400
        if pl.current_version == 0:
            # Drafts are never published or referenced by runs.
            db.session.delete(pl.versions.filter_by(version=0).one())
        new_ver = pl.current_version + 1
        ver = AiPipelineVersion(
            pipeline_id=pl.id,
            version=new_ver,
            dag_json=json.dumps(dag, ensure_ascii=False),
            remark=(data.get("remark") or f"v{new_ver}")[:255],
        )
        db.session.add(ver)
        if pl.current_version and project_id:
            from services.publications import inherit_fields
            inherit_fields(pl.versions.filter_by(version=pl.current_version).first(),
                           ver, pl, data.get("sourceVersion"))
        pl.current_version = new_ver

    pl.update_time = datetime.utcnow()
    db.session.commit()
    return jsonify(code=0, message="已更新", data=pl.to_dict(with_dag=True))


@pipeline_bp.delete("/<int:pid>")
@permission_required("ai:pipeline:edit")
@_serialized
def delete_pipeline(pid):
    pl = AiPipeline.query.get(pid)
    if not pl:
        return jsonify(code=404, message="流水线不存在"), 404
    project_id = _check_access(pl)
    if project_id:
        if pl.current_version:
            return jsonify(code=400, message="项目版本需保留追溯记录，请停用应用"), 400
        from routes.projects import project_for
        project_for(project_id, True)
    if _in_use(pid):
        return jsonify(code=400, message="请先停止运行实例再删除应用"), 400
    db.session.delete(pl)
    db.session.commit()
    return jsonify(code=0, message="已删除")


@pipeline_bp.post("/<int:pid>/start")
@permission_required("ai:pipeline:edit")
@_serialized
def start_pipeline(pid):
    pl = AiPipeline.query.get(pid)
    if not pl:
        return jsonify(code=404, message="流水线不存在"), 404
    project_id = _check_access(pl)
    if project_id:
        return jsonify(code=400, message="请通过项目中心预检并试运行"), 400
    if pl.status == "1":
        return jsonify(code=400, message="流水线已停用"), 400
    ver = AiPipelineVersion.query.filter_by(
        pipeline_id=pl.id, version=pl.current_version
    ).first()
    if not ver:
        return jsonify(code=400, message="无可用版本 DAG"), 400
    dag = ver.dag()
    try:
        presets.check_target(ver, dag)
        phase = _phase_for_dag(dag)
        norm = validate_dag(dag, phase=phase)
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400

    app = current_app._get_current_object()
    try:
        sess = pipeline_runtime.start_run(
            app=app,
            pipeline_id=pl.id,
            version_id=ver.id,
            dag=dag,
            phase=phase,
        )
    except ValueError as e:
        return jsonify(code=400, message=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(code=500, message=f"启动失败: {e}"), 500

    row = AiPipelineRun(
        run_key=sess.run_key,
        pipeline_id=pl.id,
        version_id=ver.id,
        camera_id=norm["cameraId"],
        state="running",
        started_at=datetime.utcnow(),
        metrics_json="{}",
    )
    db.session.add(row)
    db.session.commit()
    return jsonify(code=0, message="流水线已启动", data={
        **sess.to_dict(),
        "runId": row.id,
        "overlayUrl": f"/api/ai/pipeline/runs/{sess.run_key}/overlay/stream",
    })


@pipeline_bp.post("/runs/<run_key>/stop")
@permission_required("ai:pipeline:edit")
def stop_run(run_key):
    session = pipeline_runtime.get_session(run_key)
    saved = AiPipelineRun.query.filter_by(run_key=run_key).first()
    target = session or saved
    if target and _check_access(AiPipeline.query.get_or_404(target.pipeline_id)):
        return jsonify(code=400, message="请在项目中心管理此实例"), 400
    ok = pipeline_runtime.stop_run(run_key)
    pipeline_runtime.persist_run_stopped(current_app._get_current_object(), run_key, state="stopped")
    if not ok:
        # 仍更新 DB
        row = AiPipelineRun.query.filter_by(run_key=run_key).first()
        if not row:
            return jsonify(code=404, message="运行实例不存在"), 404
    return jsonify(code=0, message="已停止")


@pipeline_bp.get("/runs")
@permission_required("ai:pipeline:query")
def list_runs():
    pid = request.args.get("pipelineId")
    q = AiPipelineRun.query.filter(AiPipelineRun.pipeline_id.in_(_visible_pipelines()))
    if pid:
        q = q.filter_by(pipeline_id=int(pid))
    rows = q.order_by(AiPipelineRun.id.desc()).limit(50).all()
    live = {s["runKey"]: s for s in _visible_sessions() if not pid or s["pipelineId"] == int(pid)}
    out = []
    for r in rows:
        d = r.to_dict()
        if r.run_key in live:
            d["live"] = live[r.run_key]
        out.append(d)
    return jsonify(code=0, data={"rows": out, "live": list(live.values())})


@pipeline_bp.get("/runs/<run_key>")
@permission_required("ai:pipeline:query")
def get_run(run_key):
    row = AiPipelineRun.query.filter_by(run_key=run_key).first()
    live = pipeline_runtime.get_session(run_key)
    _check_run_access(live)
    if row:
        _check_run_access(row)
    data = row.to_dict() if row else {"runKey": run_key}
    if live:
        data["live"] = live.to_dict()
        data["state"] = "running" if live.running else data.get("state") or "stopped"
    elif not row:
        return jsonify(code=404, message="运行实例不存在"), 404
    return jsonify(code=0, data=data)


@pipeline_bp.get("/runs/<run_key>/alive")
@permission_required("ai:pipeline:query")
def run_alive(run_key):
    live = pipeline_runtime.get_session(run_key)
    _check_run_access(live)
    active = bool(live and live.running)
    return jsonify(code=0, data={"active": active, "runKey": run_key, "live": live.to_dict() if live else None})


@pipeline_bp.get("/runs/<run_key>/overlay/stream")
def overlay_stream(run_key):
    """标注 MJPEG（query jwt，供 <img> 订阅）。"""
    from flask_jwt_extended import verify_jwt_in_request
    from security import current_user, has_perm

    try:
        verify_jwt_in_request(locations=["query_string"])
    except Exception:  # noqa: BLE001
        return jsonify(code=401, message="未登录或令牌无效"), 401
    user = current_user()
    if not has_perm(user, "ai:pipeline:query") and not has_perm(user, "ai:pipeline:list"):
        return jsonify(code=403, message="没有访问权限"), 403
    tenant_scope.bind(user)
    live = pipeline_runtime.get_session(run_key)
    _check_run_access(live)
    if not live:
        return jsonify(code=404, message="运行实例不存在或未启动"), 404
    gen = pipeline_runtime.iter_overlay_mjpeg(run_key)
    return Response(
        gen,
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache"},
    )


@pipeline_bp.get("/by-camera/<int:cid>/overlay/stream")
def overlay_by_camera(cid):
    """监控墙按摄像头取当前运行中流水线叠加（query jwt）。"""
    from flask_jwt_extended import verify_jwt_in_request
    from security import current_user, has_perm

    try:
        verify_jwt_in_request(locations=["query_string"])
    except Exception:  # noqa: BLE001
        return jsonify(code=401, message="未登录或令牌无效"), 401
    user = current_user()
    if not (
        has_perm(user, "ai:pipeline:query")
        or has_perm(user, "ai:pipeline:list")
        or has_perm(user, "camera:query")
    ):
        return jsonify(code=403, message="没有访问权限"), 403
    tenant_scope.bind(user)
    live = pipeline_runtime.get_session_for_camera(cid, request.args.get("runKey"))
    _check_run_access(live)
    if not live or not live.running:
        return jsonify(code=404, message="该摄像头无运行中的流水线"), 404
    gen = pipeline_runtime.iter_overlay_mjpeg(live.run_key)
    resp = Response(
        gen,
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache"},
    )
    resp.headers["X-Pipeline-Run"] = live.run_key
    return resp


@pipeline_bp.get("/by-camera/<int:cid>/alive")
@permission_required("ai:pipeline:query")
def alive_by_camera(cid):
    live = pipeline_runtime.get_session_for_camera(cid, request.args.get("runKey"))
    _check_run_access(live)
    return jsonify(
        code=0,
        data={
            "active": bool(live and live.running),
            "instances": [s for s in _visible_sessions() if s["running"] and s["cameraId"] == cid],
            "runKey": live.run_key if live else None,
            "live": live.to_dict() if live else None,
        },
    )


@pipeline_bp.get("/<int:pid>/versions")
@permission_required("ai:pipeline:query")
def list_versions(pid):
    _check_access(AiPipeline.query.get_or_404(pid))
    query = AiPipelineVersion.query.filter_by(pipeline_id=pid).filter(AiPipelineVersion.version > 0).order_by(AiPipelineVersion.version.desc())
    return jsonify(code=0, data=[v.to_dict() for v in query])


@pipeline_bp.post("/preview")
@permission_required("ai:pipeline:edit")
def preview_graph():
    """Process an image once. No camera connection, persistence or external delivery."""
    from contextlib import closing

    try:
        with closing(pipeline_preview.Preview(request.form.get("dag"), "image")) as preview:
            data = preview.process(
                request.form.get("node"), request.files.get("file"), reference=request.files.get("reference")
            )
            return jsonify(code=0, data=data)
    except ImportError:
        current_app.logger.exception("Image preview dependency unavailable")
        return jsonify(code=503, message="单图预览暂不可用，请联系管理员检查推理组件。已保存的训练结果不受影响。"), 503
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400


@pipeline_bp.post("/tests")
@permission_required("ai:pipeline:edit")
def start_test():
    from werkzeug.exceptions import TooManyRequests

    try:
        key = pipeline_preview.start(request.get_json(silent=True))
        return jsonify(code=0, data={"id": key})
    except TooManyRequests as exc:
        return jsonify(code=429, message=exc.description), 429
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400


@pipeline_bp.post("/tests/<key>/frame")
@permission_required("ai:pipeline:edit")
def test_frame(key):
    from werkzeug.exceptions import Conflict, NotFound

    try:
        with pipeline_preview.acquire(key) as preview:
            data = preview.process(
                request.form.get("node"), request.files.get("file"), request.form.get("position")
            )
            return jsonify(code=0, data=data)
    except (Conflict, NotFound) as exc:
        return jsonify(code=exc.code, message=exc.description), exc.code
    except ValueError as exc:
        return jsonify(code=400, message=str(exc)), 400


@pipeline_bp.delete("/tests/<key>")
@permission_required("ai:pipeline:edit")
def stop_test(key):
    pipeline_preview.stop(key)
    return jsonify(code=0, message="测试已停止")


@pipeline_bp.post("/runs/<run_key>/trigger/<node_id>")
@permission_required("ai:pipeline:edit")
def trigger_output(run_key, node_id):
    import threading

    session = pipeline_runtime.get_session(run_key)
    _check_run_access(session)
    if not session or not session.running or not session.graph or session.trial:
        return jsonify(code=400, message="请先启动正式实例"), 400
    if session.binding:
        from routes.projects import project_for

        project_for(_project_id(AiPipeline.query.get_or_404(session.pipeline_id)), True)
    node = session.graph.norm["nodes"].get(node_id)
    if not node or node["type"] != "logic.result" or not node["config"].get("trigger"):
        return jsonify(code=400, message="该节点未启用 API 触发"), 400
    session.graph.state[node_id].setdefault("trigger", threading.Event()).set()
    return jsonify(code=0, message="等待下一有效帧")


@pipeline_bp.get("/runs/<run_key>/nodes/<node_id>/frame")
@permission_required("ai:pipeline:query")
def node_frame(run_key, node_id):
    session = pipeline_runtime.get_session(run_key)
    _check_run_access(session)
    data = session.previews.get(node_id) if session and session.running else None
    if not data:
        return jsonify(code=404, message="此节点未开启预览或尚无有效画面"), 404
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
