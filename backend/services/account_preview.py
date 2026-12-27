"""V4 tenancy boundary. Only the isolated Go service can settle license balances."""
import hashlib
import json
import re
from pathlib import Path

from flask import current_app, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from models.ai_model import AiModel
from models.pipeline import AiPipeline, AiPipelineVersion
from models.project import Project, Release, ControlRecord
from models.training import TrainingDataset, TrainingJob
from security import current_user, has_perm, permission_required
from services import billing
from services.asset_access import bridge_owner
from services.edge_preview import Conflict, EdgeRequest, exchange, finish
from services.organization_auth import active_org, current_context, org_map
from services.releases import require

# Only simulated applications are supplied out of the box. A saved project version
# may also exercise the accounting path. Nothing here claims a runnable binary.
SAMPLES = [
    ("sample-A", "车间安全", 1, ["安全帽", "吸烟"]),
    ("sample-A", "车间安全", 2, ["安全帽", "吸烟"]),
    ("sample-B", "行为检测", 1, ["吸烟", "跌倒"]),
]
ACTIONS = {
    "issue": ("issue", {"Limits", "Months"}),
    "activate": ("activate", {"Code"}),
    "quote": ("activate", {"Code"}),
    "terminal": ("manage", {"Name"}),
    "bind": ("manage", {"Code", "Group", "Offline"}),
    "group": ("manage", {"Device", "Group"}),
    "unbind": ("manage", {"Device", "Offline"}),
    "batchEstimate": ("deliver", {"App", "Targets"}),
    "batch": ("deliver", {"App", "Targets"}),
    "estimate": ("deliver", {"Device", "App", "Offline"}),
    "rollback": ("deliver", {"Device", "App"}),
    "deploy": ("deliver", {"Device", "App", "Offline"}),
    "uninstall": ("deliver", {"Device", "ID", "Offline"}),
    "camera": ("operate", {"Device", "Name"}),
    "task": ("operate", {"Device", "ID", "Name", "Camera", "Settings"}),
    "start": ("operate", {"Device", "ID"}),
    "stop": ("operate", {"Device", "ID"}),
    "deleteTask": ("operate", {"Device", "ID"}),
    "file": ("", {"ID"}),
    "receive": ("", {"ID", "File"}),
    "confirm": ("", {"ID", "File"}),
}


def account_info(customer, pid, project_for, manage=False):
    user = current_user()
    org = current_context(user)
    if bridge_owner() or not active_org(customer) or (org != customer and not (user.is_admin and org is None)):
        raise Forbidden("无权访问此客户账户")
    if pid:
        p = project_for(pid, manage)
        if p.org != customer:
            raise Forbidden("项目与客户不一致")
    return dict(Actor=user.id, Org=customer, Project=pid)


def model_identity(item):
    """Use the original family root, including grants, copies and re-publications."""
    seen = set()
    while item and item.kind == "model" and item.id not in seen:
        first = Release.query.filter_by(project=item.project, kind="model", family=item.family).order_by(
            Release.version, Release.id).first()
        if not first or first.id in seen:
            break
        seen.add(first.id)
        origin = first.info.get("origin")
        if origin and origin == first.parent:
            item = db.session.get(Release, origin)
            continue
        if first.source and "modelKey" in first.info:
            return f"基础模型 #{first.source}"
        if first.info.get("job"):
            return f"训练模型 #{first.info['job']}"
        return f"发布模型 #{first.id}"
    raise ValueError("无法确认模型来源")


def catalog(org, pid):
    from services.v5_market import authorized
    apps = source_catalog(org, pid)
    return authorized(org, pid, apps) if current_app.config.get("EDGE_V4_PREVIEW") else apps


def source_catalog(org, pid):
    if not pid or not has_perm(current_user(), "ai:edge:deliver"):
        return []
    apps = [dict(ID=key, Name=name, Version=v, Models=models, Chip="BM1684X", Sample=True)
            for key, name, v, models in SAMPLES]
    if current_app.config.get("EDGE_HARDWARE_ONLY"):
        apps = []
    if has_perm(current_user(), "ai:resource:list"):
        from services.resource_hub import app_catalog
        apps.extend(app_catalog(pid, org))
    if not has_perm(current_user(), "ai:pipeline:query"):
        return apps
    if current_app.config.get("EDGE_P5_PREVIEW"):
        from services.publications import catalog as published, native_catalog
        apps.extend(published(org, pid))
        if current_app.config.get("EDGE_P6_PREVIEW"):
            from services import composition
            apps.extend(native_catalog())
            apps.extend(composition.catalog(org, pid))
        return apps
    from services.eva_catalog import MODELS
    pairs = (db.session.query(AiPipeline, AiPipelineVersion)
             .join(AiPipelineVersion, db.and_(AiPipeline.id == AiPipelineVersion.pipeline_id,
                                             AiPipeline.current_version == AiPipelineVersion.version))
             .filter(AiPipeline.work_org == org, AiPipeline.status == "0"))
    for app, version in pairs:
        graph = version.dag()
        if graph.get("projectId") != pid or not app.application or app.application.chip != "BM1684X":
            continue
        models = set()
        try:
            for node in graph.get("nodes", []):
                if node["type"] not in MODELS:
                    continue
                r = require(pid, node["config"]["releaseId"], kind="model")
                if current_app.config.get("EDGE_V4_PREVIEW"):
                    from services.releases import rights, verify
                    allowed = rights(pid, r)
                    if r.project != pid and "deploy" not in allowed:
                        raise Forbidden("共享模型未授权设备下发")
                    verify(r)
                # Identity follows the model family across independent release versions.
                models.add(model_identity(r))
        except (Forbidden, KeyError, TypeError, ValueError, OSError):
            continue
        if models:
            apps.append(dict(ID=f"eva-{app.id}", Name=app.name, Version=version.version,
                             Chip=app.application.chip, Models=sorted(models), Sample=False))
    return apps


def integer(n, low=0, high=10**7):
    if type(n) is not int or not low <= n <= high:
        raise ValueError("数字超出范围")
    return n


def validated(body, scope):
    if not isinstance(body, dict) or not isinstance(body.get("Action"), str) or body["Action"] not in ACTIONS:
        raise ValueError("未知操作")
    op = body["Action"]
    perm, fields = ACTIONS[op]
    user = current_user()
    if op == "issue" and (not user.is_admin or current_context(user) is not None):
        raise Forbidden("仅平台管理员在全部组织视图可生成套餐授权码")
    if perm and not has_perm(user, "ai:edge:" + perm):
        raise Forbidden("缺少对应操作权限")
    if (op in ("issue", "activate", "quote")) != (scope["Project"] == 0):
        raise ValueError("请选择正确的客户或项目")
    if body.keys() != fields | {"Action", "Revision", "Request"}:
        raise ValueError("请求字段不匹配")
    integer(body["Revision"], 0, 2**53 - 1)
    if not isinstance(body["Request"], str) or not re.fullmatch("[0-9a-f]{32}", body["Request"]):
        raise ValueError("请求号无效")
    data = dict(body, **scope)
    for k in fields & {"Name", "Group", "Device", "ID", "Code", "File", "Camera"}:
        v = data[k]
        if not isinstance(v, str) or not v.isprintable() or len(v) > (8192 if k == "File" else 100):
            raise ValueError("字段格式错误")
        if not v.strip() and not (op == "task" and k == "ID"):
            raise ValueError("请填写完整信息")
        data[k] = v.strip()
    if "Offline" in fields and type(data["Offline"]) is not bool:
        raise ValueError("交付方式无效")
    if op == "issue":
        integer(data["Months"], 1, 120)
        limits = data["Limits"]
        if not isinstance(limits, dict) or limits.keys() != {"Hours", "GB", "Devices", "Streams", "Models"}:
            raise ValueError("套餐须提供五项额度")
        for n in limits.values():
            integer(n, -1)
    if "App" in fields:
        x = data["App"]
        keys = {"ID", "Version"} if "Targets" in fields else {"ID", "Version", "Streams"}
        if not isinstance(x, dict) or x.keys() != keys:
            raise ValueError("应用参数无效")
        version = integer(x["Version"], 1)
        item = next((a for a in catalog(scope["Org"], scope["Project"])
                     if (a["ID"], a["Version"]) == (x["ID"], version)), None)
        if not item:
            raise Forbidden("应用版本不可用，请重新选择")
        data["App"] = {k: item[k] for k in ("ID", "Name", "Version", "Models", "Chip")}
        if "Contract" in item:
            data["App"]["Contract"] = item["Contract"]
        if op == "rollback":
            if "Contract" not in item:
                raise ValueError("仅支持已发布应用回滚")
            data.update(Action="deploy", Rollback=True)
        if "Policy" in item:
            data["App"]["Policy"] = item["Policy"]
        if "Targets" not in fields:
            data["App"]["Streams"] = integer(x["Streams"], 1, 16)
        else:
            targets = data["Targets"]
            if not isinstance(targets, list) or not 1 <= len(targets) <= 16:
                raise ValueError("请选择 1 至 16 台模拟设备")
            seen = set()
            for target in targets:
                if not isinstance(target, dict) or target.keys() != {"Device", "Streams"}:
                    raise ValueError("设备信息无效")
                device = target["Device"]
                if not isinstance(device, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", device) or device in seen:
                    raise ValueError("设备编号无效或重复")
                seen.add(device)
                integer(target["Streams"], 1, 16)
    if op == "task":
        settings = data["Settings"]
        if not isinstance(settings, dict) or not 1 <= len(settings) <= 16:
            raise ValueError("请至少选择一个应用")
        for v in settings.values():
            if not isinstance(v, dict) or v.keys()-{"Params","Polygon"} not in ({"Confidence","Interval"},{"Confidence","Interval","Region"}):
                raise ValueError("包含不可修改的应用参数")
            if "Region" in v:
                from services.publications import REGIONS
                if v["Region"] not in REGIONS+["polygon"]:
                    raise ValueError("检测区域无效")
            from services.publications import ADVANCED
            params=v.get("Params",{})
            points=v.get("Polygon",[])
            if not isinstance(params,dict) or params.keys()-ADVANCED.keys():
                raise ValueError("任务参数无效")
            for key,num in params.items():
                integer(num,0,ADVANCED[key])
            if not isinstance(points,list) or len(points)>32 or (len(points)<3 if v.get("Region")=="polygon" else bool(points)):
                raise ValueError("多边形区域需要 3 至 32 个点")
            for pt in points:
                if not isinstance(pt,list) or len(pt)!=2:
                    raise ValueError("坐标格式无效")
                for coord in pt:
                    integer(coord,0,1000)
            integer(v["Confidence"], 1, 100)
            integer(v["Interval"], 0, 86400)
    if op in ("activate", "quote"):
        from services.v5_contracts import guard_activation
        guard_activation(scope["Org"], data["Code"])
    return data


def usage(org, report=None):
    """Keep the original file counter for admission, with optional scoped labels."""
    base = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    seen = set()
    breakdown = {"Datasets": 0, "Weights": 0, "Runs": 0, "Models": 0}
    roots = []
    datasets = db.session.query(TrainingDataset.id, TrainingDataset.name, TrainingDataset.owner_ref)
    for row in datasets.filter_by(work_org=org):
        directory = base / "datasets" / str(row.id)
        roots.append(("Datasets", directory, report and report.dataset(row, directory)))
    models = db.session.query(AiModel.file_path, AiModel.model_name, AiModel.owner_ref)
    for row in models.filter_by(work_org=org, public_base=False):
        path = row.file_path
        if path and not Path(path).is_absolute() and ".." not in Path(path).parts:
            label = report.label(row.model_name, owner=row.owner_ref) if report and report.models else None
            roots.append(("Models", base / path, label))
    jobs = TrainingJob.query.filter_by(work_org=org).all()
    for job in jobs:
        label = report and report.task(job)
        roots.append(("Weights", base / "training" / "weights" / str(job.id), label))
        roots.append(("Runs", base / "training" / "runs" / str(job.id), label))
    if current_app.config.get("EDGE_V4_PREVIEW"):
        from services.releases import root as version_dir
        from services.resource_hub import quarantine
        from models.project import ImportReview
        breakdown.update(Versions=0, PendingModels=0)
        owned = db.session.query(Project.id).filter_by(org=org)
        for asset in Release.query.filter(Release.project.in_(owned)):
            label = report.label(f"{asset.family} V{asset.version}", asset.project) if report and report.training else None
            roots.append(("Versions", version_dir(asset), label))
        for review in ImportReview.query.filter(ImportReview.project.in_(owned), ImportReview.status=="pending"):
            label = report.label(review.name, review.project) if report and report.resources else None
            roots.append(("PendingModels", quarantine() / review.blob, label))
    trained = sum(j.status == "done" for j in jobs)
    if current_app.config.get("EDGE_P4_PREVIEW"):
        from models.project import BuildRun
        from services.builds import folder
        for build in BuildRun.query.filter_by(org=org):
            roots.append(("Runs", folder(build.id), report and report.task(build, build=True)))
            trained += int(bool(build.evidence.get("best")))
    for kind, root, label in roots:
        previous = breakdown[kind]
        if kind not in {"Versions","PendingModels","Runs"} and (not root.is_relative_to(base) or root == base):
            continue
        if root.is_symlink() or root.resolve() != root:
            continue
        for f in ([root] if root.is_file() else root.rglob("*")):
            if f.is_symlink() or not f.is_file():
                continue
            try:
                meta = f.stat()
            except FileNotFoundError:
                continue
            identity = (meta.st_dev, meta.st_ino)
            if identity not in seen:
                seen.add(identity)
                if not (kind == "Datasets" and f == root / ".project"):
                    breakdown[kind] += meta.st_size
        if label and breakdown[kind] > previous:
            report.storage.append(dict(**label, kind=kind, bytes=breakdown[kind] - previous))
    size = sum(breakdown.values())
    from services.training_meter import total_ms, MS_PER_HOUR
    from models.training import TrainingUsage
    result = dict(GB=size / 10**9, StorageBytes=size, StorageBreakdown=breakdown,
                  Trained=trained, Hours=total_ms(db.session, org) / MS_PER_HOUR)
    if report:
        attempts = TrainingUsage.query.filter_by(org=org).order_by(TrainingUsage.id.desc()).yield_per(100)
        result.update(report.details(attempts))
    return result


def call(data):
    return exchange(data, endpoint="/v4/ledger" if current_app.config.get("EDGE_HARDWARE_ONLY") else "/v4/preview")


def customer_state(scope):
    state = call(dict(scope, Action="state"))
    if scope["Project"]:
        state["ModelRefs"] = billing.model_refs(state)
    if not current_user().is_admin:
        state.pop("Codes", None)
        state.pop("Refs", None)
        state["History"] = [
            v for v in state["History"] if (v["Project"] and v["Project"] == scope["Project"])
            or (not v["Project"] and v["Action"] == "activate")
        ]
    return state


def attach_account(bp, project_for):
    from services import composition
    composition.attach(bp, project_for)

    def enabled():
        if not current_app.config.get("EDGE_V4_PREVIEW") or bridge_owner():
            raise Forbidden("当前环境未启用 V4 测试")

    @bp.post("/accounts/<int:customer>/templates")
    @permission_required("ai:edge:list")
    def templates(customer):
        enabled()
        if not current_app.config.get("EDGE_PREVIEW_WRITES") or not current_user().is_admin or current_context(current_user()) is not None:
            raise Forbidden("仅平台可管理套餐")
        scope=account_info(customer,0,project_for)
        data=request.get_json(silent=True)
        name=data.get("name") if isinstance(data,dict) else None
        if not isinstance(name,str) or not name.isprintable() or not 1<=len(name.strip())<=40:
            raise ValueError("请填写套餐名称（最多 40 字）")
        record=ControlRecord.query.filter_by(org=0,project=0,kind="template",subject=name.strip()).first()
        if data.get("delete") is True and record:
            db.session.delete(record)
        else:
            if record:
                raise ValueError("已有同名模板，请使用新名称保存")
            package=dict(Months=data.get("Months"),Limits=data.get("Limits"))
            validated(dict(Action="issue",Request="0"*32,Revision=0,**package),scope)
            db.session.add(ControlRecord(org=0,project=0,kind="template",subject=name.strip(),
                                         actor=scope["Actor"],data=package))
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise ValueError("模板已变化，请刷新")
        return jsonify(code=0,data=True)

    @bp.get("/accounts")
    @permission_required("ai:edge:list")
    def accounts():
        enabled()
        user = current_user()
        org = current_context(user)
        platform = user.is_admin and org is None
        projects = {}
        for p in Project.query.filter(Project.org.isnot(None)).order_by(Project.id):
            try:
                project_for(p.id)
            except Forbidden:
                continue
            projects.setdefault(p.org, []).append(dict(id=p.id, name=p.name, manage=user.is_admin or p.owner == user.id))
        rows = [dict(id=d.id, name=d.dept_name, projects=projects.get(d.id, []))
                for d in org_map().values() if (platform or d.id == org) and active_org(d.id)]
        rows.sort(key=lambda x: (not x["projects"], x["id"]))
        return jsonify(code=0, data=dict(platform=platform, customers=rows))

    @bp.get("/accounts/<int:customer>/<int:pid>")
    @permission_required("ai:edge:list")
    def state_v4(customer, pid):
        enabled()
        scope = account_info(customer, pid, project_for)
        try:
            data = customer_state(scope)
        except (OSError, Conflict):
            return jsonify(code=503, message="V4 测试授权服务未连接"), 503
        report = None if pid else billing.UsageView(billing.visible_projects(customer, project_for))
        data.update(usage(customer, report), Apps=catalog(customer, pid),
                    HardwareOnly=bool(current_app.config.get("EDGE_HARDWARE_ONLY")),
                    Fleet=current_app.config.get("EDGE_P6_PREVIEW", False))
        if current_user().is_admin and current_context(current_user()) is None:
            data["Templates"] = [dict(name=t.subject, **t.data) for t in ControlRecord.query.filter_by(
                kind="template", project=0, org=0).order_by(ControlRecord.id.desc())]
        return jsonify(code=0, data=data)

    @bp.get("/accounts/<int:customer>/usage/<metric>")
    @permission_required("ai:edge:list")
    def usage_page(customer, metric):
        enabled()
        account_info(customer, 0, project_for)
        page = integer(request.args.get("page", type=int) if "page" in request.args else 1, 1, 10**7)
        size = integer(request.args.get("size", type=int) if "size" in request.args else 25, 1, 100)
        search = request.args.get("search", "").strip()
        if metric not in ("GB", "Hours", "Trained", "Devices", "Models", "Streams") or len(search) > 90:
            raise ValueError("请选择用量类型，搜索词不超过 90 字")
        visible = billing.visible_projects(customer, project_for)
        report = billing.UsageView(visible, metric=metric, page=page, size=size, search=search)
        if metric in ("Devices", "Models", "Streams"):
            data = report.orders(customer)
        else:
            snapshot = usage(customer, report)
            data = dict(rows=snapshot["rows"], total=snapshot["total"], measured=snapshot[metric])
        return jsonify(code=0, data=data)

    @bp.get("/accounts/<int:customer>/occupancy")
    @permission_required("ai:edge:list")
    def occupancy(customer):
        enabled()
        scope = account_info(customer, 0, project_for)
        revision = integer(request.args.get("revision", type=int), 0, 2**53 - 1)
        try:
            detail = billing.occupancy(scope, project_for, call, revision)
        except Conflict as exc:
            return jsonify(code=409, message=str(exc)), 409
        except OSError:
            return jsonify(code=503, message="账户明细暂时不可用，请稍后重试"), 503
        return jsonify(code=0, data=detail)

    @bp.post("/accounts/<int:customer>/<int:pid>")
    @permission_required("ai:edge:list")
    def change_v4(customer, pid):
        enabled()
        if not current_app.config.get("EDGE_PREVIEW_WRITES"):
            raise Forbidden("当前环境禁止写入")
        if (request.content_length or 0) > 32768:
            raise ValueError("请求过大")
        scope = account_info(customer, pid, project_for, True)
        body = request.get_json(silent=True)
        # Real hardware writes must go through the project fleet, including
        # offline orders. The old simulator remains a platform tool only.
        if pid and not (current_user().is_admin and current_context(current_user()) is None):
            raise Forbidden("请使用盒子下发入口。摄像头和任务仅可在盒端管理")
        data = validated(body, scope)
        op, rid = data["Action"], data["Request"]
        row = None
        try:
            if op in ("file", "receive", "confirm"):
                t = next((t for t in customer_state(scope)["Pending"] if t["ID"] == data["ID"]), None)
                if not t or not has_perm(current_user(), "ai:edge:" + ACTIONS[t["Action"]][0]):
                    raise Forbidden("无权处理此离线订单或已完成")
                if op != "confirm" and t.get("App") and (t["App"].get("Policy") or t["App"].get("Contract")):
                    app = t["App"]
                    if not any(a.get("Policy") == app.get("Policy") and a["ID"] == app["ID"]
                               and a.get("Contract")==app.get("Contract") and a["Version"]==app["Version"]
                               for a in catalog(customer, pid)):
                        raise Forbidden("应用定向授权已失效，无法继续导入")
            if op in ("file", "receive", "estimate", "quote", "batchEstimate"):
                return jsonify(code=0, data=call(data))
            # Persist the intent before dispatch. Codes and signed files are never logged.
            fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
            row = db.session.get(EdgeRequest, rid)
            if not row:
                row = EdgeRequest(id=rid, org=customer, project=pid, actor=scope["Actor"],
                                  payload={"action": op, "fingerprint": fingerprint})
                db.session.add(row)
                try:
                    db.session.commit()
                except IntegrityError:
                    db.session.rollback()
                    row = db.session.get(EdgeRequest, rid)
            if not row or row.payload.get("fingerprint") != fingerprint or row.status == "rejected":
                return jsonify(code=409, message="请求号已使用，请刷新后确认"), 409
            out = call(data)
            if row.status == "pending":
                if pid:
                    finish(row, "accepted")
                else:
                    row.status = "accepted"
                    db.session.commit()
            return jsonify(code=0, data=out)
        except Conflict as exc:
            if row and row.status == "pending":
                row.status = "rejected"
                db.session.commit()
            return jsonify(code=409, message=str(exc)), 409
        except OSError:
            return jsonify(code=503, message="授权服务暂时不可用，原请求可安全重试"), 503
