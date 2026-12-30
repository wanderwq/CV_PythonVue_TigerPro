"""V4 directed delivery. A customer grant never issues a device license."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app, jsonify, request
from werkzeug.exceptions import Forbidden
from extensions import db
from models.project import AppPublication, Project, Release, Grant, Activity, ImportReview, ResourceDelivery, ControlRecord
from models.ai_model import AiModel
from models.pipeline import AiPipeline, AiPipelineVersion
from services import customer_policy
from security import current_user, has_perm, permission_required
from services import releases as rel, resource_quality
from services.organization_auth import current_context, active_org, org_map
from services.asset_access import bridge_owner
from services.model_paths import resolve_managed_model_path


def ok(value):
    return jsonify(code=0, data=value)


def enabled(write=False):
    cfg = current_app.config
    if not cfg.get("EDGE_V4_PREVIEW") or bridge_owner() or (write and not cfg.get("EDGE_PREVIEW_WRITES")):
        raise Forbidden("资源中心未开放此操作")


def platform():
    user = current_user()
    return user.is_admin and current_context(user) is None


def require_platform():
    if not platform():
        raise Forbidden("请以平台管理员在全部组织视图操作")


def text(value, limit=100):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError("请输入有效的名称或说明")
    return value.strip()


def record(project, action, asset=None, **info):
    db.session.add(Activity(project=project, author=current_user().id, action=action, asset=asset, info=info))


def public_path(m):
    path = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], m.file_path)
    if not m.public_base or m.status != "0" or not path or not path.is_file() or path.suffix.lower() != ".onnx":
        raise ValueError("请选择已启用的公共 ONNX 单文件模型")
    return path


def project_members(p):
    from models import User
    from services.customer_policy import allowed
    config=ControlRecord.query.filter_by(org=p.org,project=0,kind="customer-config",subject="company").first()
    if not config:
        return sorted(set(p.members+[p.owner]))
    ids=[int(r.subject) for r in ControlRecord.query.filter_by(org=p.org,project=0,kind="customer-member")
         if r.data["enabled"] and allowed(r.data,p.id)]
    return [u.id for u in User.query.filter(User.id.in_(ids),User.dept_id==p.org,User.status=="0",User.del_flag=="0")]


def recipients(row):
    policy=ControlRecord.query.filter_by(org=row.customer,project=row.target,kind="audience",subject=str(row.id)).first()
    return policy.data["members"] if policy else []


def in_audience(row):
    members=recipients(row)
    if not members:
        return True
    from flask import has_request_context
    if has_request_context():
        user=current_user()
        return bool(user and (user.is_admin or user.id in members))
    return rel.worker_actor.get() in members


def enabled_offer(row):
    if row.revoked or row.expires <= datetime.utcnow() or not in_audience(row):
        return False
    if row.grant_id:
        grant = db.session.get(Grant, row.grant_id)
        return bool(grant and rel.accessible(grant))
    return True


def app_catalog(pid, org):
    if not current_app.config.get("EDGE_V4_PREVIEW"):
        return []
    apps = {}
    for row in ResourceDelivery.query.filter_by(target=pid, customer=org, kind="app").order_by(ResourceDelivery.id):
        if not enabled_offer(row) or "deploy" not in row.rights:
            continue
        data = row.content
        if rel.fingerprint(data) != row.digest:
            continue
        try:
            for dep in data["dependencies"]:
                a = db.session.get(Release, dep["id"])
                if not a or a.digest != dep["digest"]:
                    raise ValueError()
                rel.verify(a)
        except (OSError, ValueError, Forbidden):
            continue
        key = data["app"]
        models = data["models"]
        fields = [key, row.version, "BM1684X", models]
        extra = {}
        if data.get("publication"):
            from services.publications import checked, contract
            pub = db.session.get(AppPublication, data["publication"])
            try:
                checked(pub)
            except (OSError,ValueError,Forbidden):
                continue
            fields.append(pub.digest)
            extra["Contract"] = contract(pub)
        manifest = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
        apps[key, row.version] = dict(
            ID=key, Version=row.version, Name=row.name, Models=models, Chip="BM1684X", **extra,
            Policy=dict(Grant=row.id, Customer=org, Project=pid, Version=row.version,
                        Expires=int(row.expires.replace(tzinfo=timezone.utc).timestamp()),
                        Manifest=hashlib.sha256(manifest.encode()).hexdigest()))
    return list(apps.values())


def application(source):
    from services.account_preview import model_identity
    from services.eva_catalog import MODELS
    if source == "lamp":
        return "指示灯巡检（示例）", 1, dict(app="offer-lamp", models=["指示灯状态"], dependencies=[],
                                    graph={"steps": ["摄像头", "指示灯检测", "异常告警"]})
    v = db.session.get(AiPipelineVersion, int(source))
    app = v.pipeline if v else None
    if not app or app.status != "0" or not app.application or app.application.chip != "BM1684X":
        raise ValueError("所选版本无法下发")
    graph = v.dag()
    pid = graph.get("projectId")
    p = db.session.get(Project, pid) if type(pid) is int else None
    if not p or not p.org or p.org != app.work_org:
        raise Forbidden("应用和项目归属不一致")
    if current_app.config.get("EDGE_P5_PREVIEW"):
        from services.publications import checked
        pub = AppPublication.query.filter_by(revision=v.id,project=pid,org=p.org).first()
        m = checked(pub)
        if rel.fingerprint(graph) != m["graphDigest"]:
            raise ValueError("发布编排已变化")
        indices = {node["id"]: i for i,node in enumerate(m["graph"]["nodes"])}
        topology = dict(nodes=[dict(index=i,type=node["type"]) for i,node in enumerate(m["graph"]["nodes"])],
                        edges=[[indices[a],indices[b]] for a,b in m["graph"]["edges"]])
        return m["name"], v.version, dict(app="offer-"+m["app"], publication=pub.id, models=m["models"],
                                         dependencies=m["dependencies"], graph=topology, graphDigest=m["graphDigest"])
    deps, models = [], set()
    for node in graph.get("nodes", []):
        if node.get("type") not in MODELS:
            continue
        rid = node.get("config", {}).get("releaseId")
        a = db.session.get(Release, rid) if type(rid) is int else None
        if not a or a.kind != "model" or a.project != pid:
            raise Forbidden("应用必须绑定本项目可再分发的模型版本")
        rel.verify(a)
        models.add(model_identity(a))
        deps.append(dict(id=a.id, digest=a.digest, version=a.version))
    if not models:
        raise ValueError("应用没有绑定模型版本")
    # Do not distribute node credentials, endpoints, weights or arbitrary configuration.
    topology = [dict(index=i, type=n.get("type")) for i, n in enumerate(graph.get("nodes", []))]
    node_ids = {str(n.get("id")): i for i,n in enumerate(graph.get("nodes", []))}
    edges = []
    for edge in graph.get("edges", []):
        if isinstance(edge, dict):
            ids = [edge.get("source", edge.get("from")), edge.get("target", edge.get("to"))]
        elif isinstance(edge, list) and len(edge) >= 2:
            ids = edge[:2]
        else:
            continue
        if all(str(k) in node_ids for k in ids):
            edges.append([node_ids[str(k)] for k in ids])
    return app.name, v.version, dict(app=f"offer-eva-{app.id}", models=sorted(models), dependencies=deps,
                                     graph=dict(nodes=topology, edges=edges, version=v.id), graphDigest=rel.fingerprint(graph))


def resolve_source(key, actor):
    kind, _, source = key.partition(":")
    if kind == "app":
        name, version, data = application(source)
        return None, "app", name, version, data
    if key == "data:lamp":
        a = rel.publish(0, actor, "data", "指示灯检测（合成示例）", None, resource_quality.fixture, commit=False)
    elif kind == "public":
        m = AiModel.query.filter_by(id=int(source), public_base=True, status="0").first_or_404()
        path = public_path(m)
        a = rel.publish(0, actor, "model", f"{m.model_name[:80]} #{m.id}", m.id,
                        lambda _: (rel.sha(path), dict(filename="model.onnx", publicId=m.id, modelKey=m.model_key)),
                        commit=False)
    elif kind == "asset":
        a = Release.query.filter_by(id=int(source)).first_or_404()
        if a.kind not in ("model", "data"):
            raise ValueError("版本类型不支持")
    else:
        raise ValueError("请选择可下发的版本")
    rel.verify(a)
    return a, a.kind, a.family, a.version, dict(asset=a.id)


def sources():
    rows = [dict(key="data:lamp", kind="data", label="指示灯检测 · 合成示例（4 张）"),
            dict(key="app:lamp", kind="app", label="指示灯巡检 · 示例应用 V1")]
    for a in Release.query.order_by(Release.id.desc()):
        if a.project and a.kind in ("data", "model"):
            rows.append(dict(key=f"asset:{a.id}", kind=a.kind, label=f"项目 {a.project} · {a.family} V{a.version}",
                             trainable=a.kind == "data" or a.info.get("filename", "").endswith(".pt")))
    for m in AiModel.query.filter_by(public_base=True, status="0").order_by(AiModel.id):
        try:
            public_path(m)
        except ValueError:
            continue
        rows.append(dict(key=f"public:{m.id}", kind="model", label=f"公共 · {m.model_name} #{m.id}"))
    for v in AiPipelineVersion.query.order_by(AiPipelineVersion.id.desc()):
        if current_app.config.get("EDGE_P5_PREVIEW") and not AppPublication.query.filter_by(revision=v.id).first():
            continue
        a = v.pipeline
        if a and a.status == "0" and a.application and a.application.chip == "BM1684X":
            rows.append(dict(key=f"app:{v.id}", kind="app", label=f"{a.name} V{v.version} · #{a.id}"))
    return rows


def scan(path):
    script = Path(__file__).with_name("resource_scan.py")
    with tempfile.TemporaryDirectory() as work:
        try:
            proc = subprocess.run([sys.executable, "-I", "-B", str(script), str(path)], cwd=work,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={"PATH":os.defpath, "OPENBLAS_NUM_THREADS":"1", "OMP_NUM_THREADS":"1"},
                                  timeout=24, check=True)
            return json.loads(proc.stdout)
        except (subprocess.SubprocessError, ValueError, OSError):
            return dict(ok=False, reason="隔离检查进程不可用或超时")


def quarantine():
    return rel.storage().parent / "p3-reviews"


def review_data(r):
    return dict(id=r.id, project=r.project, author=r.author, name=r.name, digest=r.digest, size=r.size,
                report=r.report, status=r.status, reviewer=r.reviewer, note=r.note, asset=r.asset,
                created=r.created.isoformat()+"Z", self=r.author == current_user().id)


def delivery_data(r):
    info = dict(id=r.id, members=recipients(r) if platform() else [], target=r.target, customer=r.customer, name=r.name, kind=r.kind, version=r.version,
                digest=r.digest, rights=r.rights, expires=r.expires.isoformat()+"Z", issuer=r.issuer,
                active=enabled_offer(r), revoked=r.revoked, asset=r.content.get("asset"), created=r.created.isoformat()+"Z")
    if info["active"] and "graph" in r.rights and has_perm(current_user(), "ai:pipeline:query"):
        info["graph"] = r.content.get("graph")
    if info["active"] and r.kind == "data":
        info["quality"] = r.content.get("quality")
    return info


def attach_resources(bp, project_for):
    @bp.get("/resources")
    @permission_required("ai:resource:list")
    def hub():
        enabled()
        user, admin = current_user(), platform()
        projects = []
        for p in Project.query.order_by(Project.id):
            if not p.org or not active_org(p.org):
                continue
            try:
                project_for(p.id)
            except Forbidden:
                continue
            projects.append(dict(id=p.id, name=p.name, customer=p.org, company=org_map()[p.org].dept_name,members=project_members(p) if admin else [],
                                 manage=user.is_admin or p.owner == user.id or customer_policy.manager()))
        ids = {p["id"]:p["customer"] for p in projects}
        rows = ResourceDelivery.query.filter(ResourceDelivery.target.in_(ids)).order_by(ResourceDelivery.id.desc())
        reviews = ImportReview.query.filter(ImportReview.project.in_(ids)).order_by(ImportReview.id.desc())
        return ok(dict(platform=admin, projects=projects, sources=sources() if admin else [],
                       deliveries=[delivery_data(r) for r in rows if ids[r.target] == r.customer and in_audience(r)],
                       reviews=[review_data(r) for r in reviews if r.author == user.id or
                                has_perm(user, "ai:resource:review")]))

    @bp.post("/resources/send")
    @permission_required("ai:resource:send")
    def send():
        enabled(True)
        require_platform()
        d = request.get_json(silent=True) or {}
        if type(d.get("target")) is not int or type(d.get("customer")) is not int:
            raise ValueError("请选择接收项目")
        p = project_for(d["target"])
        if not p.org or p.org != d["customer"] or not active_org(p.org):
            raise Forbidden("客户与接收项目不匹配")
        members=d.get("members",[])
        if not isinstance(members,list) or not all(type(v)==int and v in project_members(p) for v in members):
            raise ValueError("接收人必须是接收项目的成员")
        days = d.get("days")
        if type(days) is not int or not 1 <= days <= 3650:
            raise ValueError("有效期须为 1 至 3650 天")
        author = current_user().id
        a, kind, name, version, content = resolve_source(text(d.get("source")), author)
        if a and a.project == p.id:
            raise ValueError("接收项目已拥有此版本")
        options = {"view"}
        if kind == "app":
            options.update(["graph","deploy"])
        else:
            if kind == "model":
                options.add("deploy")
            options.add("use")
            if not a.info.get("publicId"):
                options.update(["copy","download"])
                if kind == "data" or a.info.get("filename","").endswith(".pt"):
                    options.add("train")
        supplied = d.get("rights")
        if not isinstance(supplied, list) or not all(isinstance(k, str) and k in options for k in supplied):
            raise ValueError("包含此版本未开放的权限")
        rights = sorted(set(supplied) | {"view"})
        if kind == "model" and "deploy" in rights and "use" not in rights:
            raise ValueError("模型用于设备下发需要同时允许使用")
        if "train" in rights and "use" not in rights:
            raise ValueError("训练授权需要同时允许使用")
        expires = datetime.utcnow() + timedelta(days=days)
        grant_id = None
        if a:
            if kind == "data":
                content["quality"] = resource_quality.report(a)
            grant = Grant(asset=a.id, issuer=a.project, target=p.id, rights=rights, expires=expires, author=author)
            db.session.add(grant)
            db.session.flush()
            grant_id = grant.id
        digest = a.digest if a else rel.fingerprint(content)
        for existing in ResourceDelivery.query.filter_by(target=p.id, kind=kind, digest=digest, revoked=False):
            if enabled_offer(existing):
                raise ValueError("该项目已有此版本的有效授权，请先撤销再调整")
        item = ResourceDelivery(customer=p.org, target=p.id, issuer=author, kind=kind, name=name,
                                version=version, content=content, digest=digest, rights=rights,
                                grant_id=grant_id, expires=expires)
        db.session.add(item)
        db.session.flush()
        if members:
            db.session.add(ControlRecord(org=p.org,project=p.id,kind="audience",actor=author,
                          subject=str(item.id),data={"members":sorted(set(members))}))
        record(p.id, "接收定向资源", a.id if a else None, delivery=item.id, digest=digest, rights=rights)
        db.session.commit()
        return ok(delivery_data(item))

    @bp.post("/resources/<int:rid>/revoke")
    @permission_required("ai:resource:send")
    def withdraw(rid):
        enabled(True)
        require_platform()
        r = ResourceDelivery.query.get_or_404(rid)
        if not r.revoked:
            r.revoked = True
            if r.grant_id:
                db.session.get(Grant, r.grant_id).revoked = True
            record(r.target, "撤销定向授权", r.content.get("asset"), delivery=r.id)
            db.session.commit()
        return ok(delivery_data(r))

    @bp.post("/resources/<int:pid>/imports")
    @permission_required("ai:resource:list")
    def submit(pid):
        enabled(True)
        p = project_for(pid)
        if not p.org or not active_org(p.org):
            raise Forbidden("请先选择客户项目")
        user = current_user()
        f = request.files.get("file")
        ext = Path(f.filename or "").suffix.lower() if f else ""
        if ext not in (".onnx", ".pt") or not has_perm(user, "ai:resource:" + ext[1:]):
            raise Forbidden("请检查格式和 PT 或 ONNX 导入权限")
        name = text(request.form.get("name"))
        if (request.content_length or 0) > 257*1024**2:
            raise ValueError("单文件上限 256 MB")
        folder = quarantine()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / (uuid.uuid4().hex + ext)
        size = 0
        try:
            with path.open("xb") as out:
                while chunk := f.stream.read(1024*1024):
                    size += len(chunk)
                    if size > 256*1024**2:
                        raise ValueError("当前隔离检查支持不超过 256 MB 的单文件")
                    out.write(chunk)
            digest = rel.sha(path)
            report = scan(path)
            passed = report.get("ok") is True and digest == rel.sha(path)
            if not passed:
                path.unlink(missing_ok=True)
            item = ImportReview(name=name, author=user.id, project=pid, size=size, digest=digest, report=report,
                                blob=path.name, status="pending" if passed else "blocked")
            db.session.add(item)
            db.session.flush()
            record(pid, "提交模型检查", review=item.id, digest=digest, status=item.status)
            db.session.commit()
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return ok(review_data(item))

    @bp.post("/resources/imports/<int:rid>/decision")
    @permission_required("ai:resource:review")
    def decide(rid):
        enabled(True)
        r = ImportReview.query.get_or_404(rid)
        p = project_for(r.project)
        if not p.org or not active_org(p.org):
            raise Forbidden("项目客户无效")
        user = current_user()
        if not platform():
            raise Forbidden("请返回平台管理独立审核外部模型")
        if r.author == user.id:
            raise Forbidden("提交人与审核人必须不同")
        d = request.get_json(silent=True) or {}
        if d.get("digest") != r.digest or type(d.get("approve")) is not bool:
            raise ValueError("请核对审批对象与摘要")
        note = text(d.get("note"), 400)
        changed = ImportReview.query.filter_by(id=rid, status="pending").update(dict(
            status="approved" if d["approve"] else "rejected", reviewer=user.id, note=note, decided=datetime.utcnow()))
        if not changed:
            raise ValueError("当前记录不可重复审核")
        path = quarantine() / r.blob
        if d["approve"]:
            if not r.report.get("ok") or not path.is_file() or path.is_symlink() or rel.sha(path) != r.digest:
                raise ValueError("文件已变化，请重新送审")
            def build(dest):
                weight = dest / ("model" + path.suffix)
                shutil.copyfile(path, weight)
                if rel.sha(weight) != r.digest:
                    raise ValueError("文件在审批期间发生变更")
                return r.digest, dict(filename=weight.name, review=rid, checkedBy=user.id, classes=[])
            asset = rel.publish(r.project, r.author, "model", r.name, None, build, commit=False)
            r.asset = asset.id
        record(p.id, "模型审核通过" if d["approve"] else "模型审核驳回", r.asset, review=rid, digest=r.digest)
        db.session.commit()
        path.unlink(missing_ok=True)
        return ok(review_data(r))
