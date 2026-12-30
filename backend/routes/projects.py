"""Project workspace, explicit lineage, controlled reuse and evaluation."""

import hashlib
import io
import json
import shutil
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, send_file
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from models import User
from models.ai_model import AiModel
from models.project import Activity, Grant, Project, Release
from models.training import TrainingDataset, TrainingJob
from security import current_user, has_perm, permission_required
from services import releases as rel, asset_access as access
from services.organization_auth import current_context
from services.edge_preview import attach_edge
from services.account_preview import attach_account
from services.customer_workspace import attach_workspace
from services.resource_hub import attach_resources
from services.builds import attach_builds
from services.publications import attach_publications
from services.fleet import attach_fleet
from services.training import normalize_train_hyperparams, test_predict

project_bp = Blueprint("projects", __name__, url_prefix="/api/ai/projects")


@project_bp.errorhandler(ValueError)
@project_bp.errorhandler(OSError)
@project_bp.errorhandler(IntegrityError)
def invalid(exc):
    db.session.rollback()
    message = str(exc) if isinstance(exc, ValueError) else "文件不可用或版本冲突，请刷新后检查"
    return jsonify(code=400, message=message), 400


def ok(data=None):
    return jsonify(code=0, data=data)


def project_for(pid, owner=False):
    user = current_user()
    p = db.session.get(Project, int(pid))
    from services.customer_policy import profile, allowed, project_write
    policy = profile(user)
    if policy:
        if (not p or p.org != policy['org'] or not allowed(policy,p.id)
                or current_context(user) != p.org or (owner and not project_write(policy))):
            raise Forbidden("没有该项目的操作权限")
        return p
    if not p or (not user.is_admin and user.id != p.owner and (owner or user.id not in p.members)):
        raise Forbidden("无项目权限")
    if owner and access.bridge_owner():
        access.require_owner(p)
    org = current_context(user)
    if p.org != org and not (user.is_admin and org is None):
        raise Forbidden("请切换项目所属组织")
    return p


attach_edge(project_bp, project_for)
attach_account(project_bp, project_for)
attach_workspace(project_bp, project_for)
attach_resources(project_bp, project_for)
attach_builds(project_bp, project_for)
attach_publications(project_bp, project_for)
attach_fleet(project_bp, project_for)
from services import hosted_v53
hosted_v53.attach(project_bp)


def audit(pid, action, aid=None, **info):
    entry = Activity(project=pid, asset=aid, author=current_user().id, action=action, info=info)
    db.session.add(entry)
    db.session.commit()
    return ok(entry.id)


def project_detail(p):
    from services.customer_policy import profile
    policy = profile()
    return dict(
        id=p.id,
        name=p.name,
        members=p.members,
        owner=p.owner,
        org=p.org,
        manage=(p.owner_ref == access.bridge_owner() if access.bridge_owner()
                else bool(policy["manager"] or set(policy["features"]).intersection({"data","train"}))
                if policy else current_user().is_admin or p.owner == current_user().id),
    )


@project_bp.get("")
@permission_required("ai:training:list")
def projects():
    rows = []
    for p in Project.query.order_by(Project.id.desc()).all():
        try:
            rows.append(project_detail(project_for(p.id)))
        except Forbidden:
            continue
    return ok(rows)


@project_bp.post("")
@permission_required("ai:training:add")
def create():
    u = current_user()
    name = str(request.json.get("name") or "").strip()
    if not name or len(name) > 100:
        raise ValueError("项目名称须在 1 到 100 字之间")
    p = Project(owner_ref=access.actor(), name=name, owner=u.id, org=current_context(u))
    db.session.add(p)
    db.session.commit()
    return ok(project_detail(p))


def _eligible_members(org):
    from models.organization import OrgMembership
    from services.organization_auth import active_org
    if not org or not active_org(org):
        raise Forbidden("项目未关联有效组织")
    now = datetime.utcnow()
    current = db.session.query(OrgMembership.user_id).filter(
        OrgMembership.org_id == org, OrgMembership.status == "0",
        OrgMembership.valid_from <= now,
        db.or_(OrgMembership.valid_to.is_(None), OrgMembership.valid_to > now))
    legacy = db.and_(User.org_auth_migrated.is_(False), User.dept_id == org,
                     ~User.id.in_(db.session.query(OrgMembership.user_id)))
    return User.query.filter(User.status == "0", User.del_flag == "0",
                             db.or_(User.id.in_(current), legacy))


@project_bp.get("/<int:pid>/member-options")
@permission_required("ai:training:edit")
def member_options(pid):
    p = project_for(pid, True)
    rows = _eligible_members(p.org).filter(User.id != p.owner).order_by(User.id)
    return ok([dict(id=u.id, name=u.nickname or u.username) for u in rows])


@project_bp.put("/<int:pid>/members")
@permission_required("ai:training:edit")
def members(pid):
    p = project_for(pid, True)
    ids = set(map(int, request.json.get("members", [])))
    candidates = (_eligible_members(p.org) if p.org is not None else
                  User.query.filter_by(status="0", del_flag="0"))
    if ids and candidates.filter(User.id.in_(ids)).count() != len(ids):
        raise Forbidden("请选择项目所属组织内的有效成员")
    p.members = sorted(ids)
    return audit(pid, "更新成员", members=p.members)


def asset_data(pid, a):
    shared = pid != a.project and current_app.config.get("EDGE_V4_PREVIEW")
    info = {k:v for k,v in a.info.items() if k in {"counts","classes","filename","modelKey","splitBasis",
                                                  "added","modified","removed"}} if shared else a.info
    return dict(
        id=a.id,
        kind=a.kind,
        project=a.project,
        family=a.family,
        version=a.version,
        parent=a.parent,
        source=None if shared else a.source,
        digest=a.digest,
        info=info,
        rights=sorted(rel.rights(pid, a)),
        created=a.created.isoformat(),
        author=a.author,
    )


@project_bp.get("/<int:pid>")
@permission_required("ai:training:query")
def overview(pid):
    p = project_for(pid)
    grants = Grant.query.filter((Grant.issuer == pid) | (Grant.target == pid)).order_by(Grant.id.desc()).all()
    shared = [g.asset for g in grants if g.target == pid and rel.accessible(g)]
    assets = (
        Release.query.filter((Release.project == pid) | Release.id.in_(shared))
        .order_by(Release.id.desc())
        .all()
    )
    activity = Activity.query.filter_by(project=pid).order_by(Activity.id.desc()).limit(100).all()
    jobs = [
        dict(j.to_dict(), inputs=j.hyperparams_dict())
        for j in TrainingJob.query.order_by(TrainingJob.id.desc()).all()
        if j.hyperparams_dict().get("projectId") == pid
    ]
    return ok(
        dict(
            project=project_detail(p),
            assets=[asset_data(pid, a) for a in assets],
            jobs=jobs,
            grants=[
                dict(
                    id=g.id,
                    asset=g.asset,
                    issuer=g.issuer,
                    target=g.target,
                    rights=g.rights,
                    expires=g.expires.isoformat(),
                    active=rel.accessible(g),
                )
                for g in grants
            ],
            activity=[
                dict(
                    id=e.id,
                    action=e.action,
                    asset=e.asset,
                    author=e.author,
                    created=e.created.isoformat(),
                    info=e.info,
                )
                for e in activity
            ],
        )
    )


@project_bp.post("/<int:pid>/data")
@permission_required("ai:training:edit")
def freeze(pid):
    project = project_for(pid, True)
    d = request.json
    ds = TrainingDataset.query.get_or_404(int(d["datasetId"]))
    access.require_owner(ds)
    if current_app.config.get("EDGE_V4_PREVIEW") and ds.work_org != project.org:
        raise Forbidden("数据集与项目所属客户不一致，历史资产须先核实归属")
    marker = Path(current_app.config["UPLOAD_FOLDER"]) / "datasets" / str(ds.id) / ".project"
    if marker.exists() and int(marker.read_text()) != pid:
        raise Forbidden("草稿属于其他项目")
    parent = rel.require(pid, d["parent"], "copy", "data") if d.get("parent") else None
    family = d.get("family", "").strip() or (parent.family if parent else ds.name)
    latest = (
        Release.query.filter_by(project=pid, kind="data", family=family)
        .order_by(Release.version.desc())
        .first()
    )
    if latest and not parent:
        if latest.source == ds.id:
            parent = latest
        else:
            raise ValueError("已有同名数据集，请明确选择父版本")
    if latest and parent and latest.project == pid and parent.project != pid:
        raise ValueError("请使用新系列名称复制其他项目的版本")
    if parent and latest and parent.family != family:
        raise ValueError("父版本与系列不匹配")
    a = rel.publish(
        pid,
        current_user().id,
        "data",
        family,
        ds.id,
        lambda dest: rel.snapshot_data(ds, dest, parent, d.get("negative") is True, d.get("groupSources") is True,
                                       new_baseline=bool(parent and parent.family != family and not latest)),
        parent.id if parent else None,
    )
    return ok(asset_data(pid, a))


@project_bp.post("/<int:pid>/fork/<int:aid>")
@permission_required("ai:training:add")
def fork(pid, aid):
    project_for(pid, True)
    a = rel.require(pid, aid, "copy")
    path = rel.verify(a)
    if a.kind == "model":
        item = rel.publish_weight(
            pid, current_user().id, path, a.family + " 副本", None, dict(a.info, origin=aid), aid
        )
        return ok(dict(asset=item.id))
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        raise ValueError("无效的派生方式")
    repair = body.get("repair") is True
    # Preserve split-qualified names, including the same stem in different splits.
    names = [f.stem for part in ("train", "val") for f in (rel.root(a)/"images"/part).glob("*")]
    grouped = repair or len(names) != len(set(names))
    ds = TrainingDataset(owner_ref=access.actor(), name=f"{a.family} · v{a.version} 派生草稿",
                         format="yolo" if grouped else "yolo_flat", status="draft")
    ds.set_class_list(a.info["classes"])
    db.session.add(ds)
    db.session.flush()
    raw = Path(current_app.config["UPLOAD_FOLDER"]) / "datasets" / str(ds.id) / "raw"
    splits = {}
    try:
        for tree in ("images", "labels"):
            (raw / tree).mkdir(parents=True)
        for split in (("train", "val", "test") if repair else ("train", "val")):
            part = split if grouped else ""
            for tree in ("images", "labels"):
                (raw / tree / part).mkdir(exist_ok=True)
            for f in (rel.root(a) / "images" / split).glob("*"):
                if f.suffix.lower() not in rel.IMG_EXTENSIONS:
                    continue
                if not grouped:
                    splits[f.name] = split
                shutil.copyfile(f, raw / "images" / part / f.name)
                label = f.stem + ".txt"
                shutil.copyfile(rel.root(a) / "labels" / split / label, raw / "labels" / part / label)
        (raw.parent / ".project").write_text(str(pid))
        (raw.parent / ".parent.json").write_text(json.dumps(dict(release=aid, splits=splits, grouped=grouped, repair=repair)))
        ds.storage_path = f"datasets/{ds.id}/raw"
        audit(pid, "派生标注草稿", aid, datasetId=ds.id)
        return ok(dict(datasetId=ds.id))
    except Exception:
        shutil.rmtree(raw, ignore_errors=True)
        raise


@project_bp.post("/<int:pid>/jobs")
@permission_required("ai:training:add")
def plan_job(pid):
    project_for(pid, owner=bool(access.bridge_owner()))
    d = request.json
    a = rel.require(pid, d["snapshotId"], "train", "data")
    base = d.get("baseModel", "yolo11s.pt")
    if base not in {"yolo11n.pt", "yolo11s.pt", "yolov8n.pt", "yolov8s.pt"}:
        raise ValueError("基座模型不可用")
    hp = normalize_train_hyperparams(d)
    hp.update(snapshotId=a.id, projectId=pid, createdBy=current_user().id, digest=a.digest)
    if d.get("parentModelId"):
        parent = rel.require(pid, d["parentModelId"], "train", "model")
        if not parent.info["filename"].endswith(".pt"):
            raise ValueError("微调需要 PT 权重")
        if parent.info.get("classes") and parent.info["classes"] != a.info["classes"]:
            raise ValueError("请先核对父模型类别表")
        hp.update(parentModelId=parent.id, parentDigest=parent.digest)
        base = f"{parent.family} v{parent.version}"
    job = TrainingJob(
        owner_ref=access.actor(),
        job_name=(d.get("jobName") or a.family)[:128],
        base_model=base,
        status="pending",
        total_epochs=hp["epochs"],
    )
    job.set_hyperparams(hp)
    db.session.add(job)
    db.session.flush()
    job.run_name = f"train_{job.id}"
    audit(pid, "新建待启动任务", a.id, job=job.id, parent=hp.get("parentModelId"))
    return ok(job.to_dict())


@project_bp.post("/<int:pid>/models")
@permission_required("ai:training:edit")
def register(pid):
    project = project_for(pid, True)
    d = request.json
    parent = None
    if d.get("jobId"):
        job = TrainingJob.query.get_or_404(int(d["jobId"]))
        access.require_owner(job)
        if current_app.config.get("EDGE_V4_PREVIEW") and job.work_org != project.org:
            raise Forbidden("训练任务与项目客户不一致")
        hp = job.hyperparams_dict()
        if hp.get("projectId", pid) != pid:
            raise Forbidden("任务不属于此项目")
        if job.status != "done" or not job.output_weight_path:
            raise ValueError("请先完成训练")
        path = Path(current_app.config["UPLOAD_FOLDER"]) / job.output_weight_path
        src = job.id
        parent = hp.get("parentModelId")
        a = rel.require(pid, hp["snapshotId"], kind="data") if hp.get("snapshotId") else None
        info = dict(
            job=src,
            snapshotId=hp.get("snapshotId"),
            metrics=job.metrics_dict().get("latest", {}),
            classes=a.info["classes"] if a else [],
            legacy=a is None,
            params=hp,
        )
        name = a.family if a else job.job_name
    else:
        if not has_perm(current_user(), "ai:model:download"):
            raise Forbidden("缺少权重导出权限")
        from routes.ai_model import _resolve_detect_runtime

        m = AiModel.query.get_or_404(int(d["modelId"]))
        access.require_owner(m)
        if current_app.config.get("EDGE_V4_PREVIEW") and (m.work_org != project.org or m.public_base):
            raise Forbidden("请通过资源中心指定客户和版本，不能直接导出公共权重")
        if (
            m.task
            not in {
                "object-detection",
                "image-classification",
                "pose-estimation",
                "instance-segmentation",
                "image-segmentation",
                "oriented-object-detection",
            }
            or m.status != "0"
        ):
            raise ValueError("请使用启用的单文件视觉模型")
        path = Path(_resolve_detect_runtime(m)[1])
        src = m.id
        info = dict(modelKey=m.model_key, task=m.task, legacy=True)
        name = m.model_name
    a = rel.publish_weight(
        pid, current_user().id, path, (d.get("family") or name).strip()[:100], src, info, parent
    )
    return ok(asset_data(pid, a))


@project_bp.post("/<int:pid>/compare")
@permission_required("ai:training:query")
def compare(pid):
    project_for(pid)
    ids = list(dict.fromkeys(map(int, request.form.getlist("models"))))
    if not 1 <= len(ids) <= 2:
        raise ValueError("请选择一到两个版本")
    assets = [rel.require(pid, i, kind="model") for i in ids]
    if request.form.get("dataset"):
        dataset = rel.require(pid, request.form["dataset"], kind="data")
        if dataset.project != pid:
            raise Forbidden("独立评估需使用本项目的验证或测试集")
        split = request.form.get("split", "val")
        if split not in ("val", "test") or not dataset.info["counts"].get(split):
            raise ValueError("选定划分无样本")
        if any(a.info.get("classes") and a.info["classes"] != dataset.info["classes"] for a in assets):
            raise ValueError("评估集和模型的类别表不一致")
        rel.verify(dataset)
        results = []
        import yaml

        from services.training import validate_model

        with tempfile.TemporaryDirectory() as tmp:
            spec = rel.spec(rel.root(dataset), dataset.info["classes"])
            spec["val"] = "images/" + split
            path = Path(tmp) / "evaluation.yaml"
            path.write_text(yaml.safe_dump(spec, allow_unicode=True))
            for a in assets:
                metrics = validate_model(
                    rel.verify(a),
                    path,
                    device=request.form.get("device", "0")
                    if request.form.get("device") in ("cpu", "0")
                    else "0",
                )
                results.append(dict(metrics=metrics))
        entry = audit(
            pid,
            "数据集评估",
            ids[0],
            models=ids,
            dataset=dataset.id,
            split=split,
            digest=dataset.digest,
            metrics=results,
        )
        return ok(dict(results=results, report=entry.get_json()["data"]))
    image = request.files["file"].read(12 * 1024 * 1024 + 1)
    conf = float(request.form.get("conf", 0.25))
    if not 0 < conf < 1 or len(image) > 12 * 1024 * 1024:
        raise ValueError("请检查阈值及图片大小")
    results = [test_predict(rel.verify(a), image, conf) for a in assets]
    record = audit(
        pid,
        "同图评估",
        ids[0],
        models=ids,
        image=hashlib.sha256(image).hexdigest(),
        conf=conf,
        counts=[r["count"] for r in results],
    )
    return ok(dict(results=results, report=record.get_json()["data"]))


@project_bp.post("/<int:pid>/review")
@permission_required("ai:training:edit")
def review(pid):
    project_for(pid, True)
    d = request.json
    report = (
        Activity.query.filter_by(id=d["report"], project=pid)
        .filter(Activity.action.in_(["同图评估", "数据集评估"]))
        .first_or_404()
    )
    model = rel.require(pid, d["asset"], kind="model")
    if model.id not in report.info["models"] or not d.get("reason", "").strip():
        raise ValueError("请填写有效的评估结论")
    return audit(
        pid,
        "允许试运行" if d.get("approve") else "退回评估",
        model.id,
        report=report.id,
        reason=d["reason"][:500],
    )


@project_bp.post("/<int:pid>/grant")
@permission_required("ai:training:edit")
def grant(pid):
    p = project_for(pid, True)
    d = request.json
    a = rel.require(pid, d["asset"], "delegate")
    target = db.session.get(Project, int(d["target"]))
    if (
        not target
        or target.id == pid
        or target.id == a.project
        or (target.org != p.org and not current_user().is_admin)
    ):
        raise ValueError("目标项目无效")
    if current_app.config.get("EDGE_V4_PREVIEW") and target.org != p.org:
        raise Forbidden("跨客户下发请使用资源中心")
    allowed = set(d.get("rights") or [])
    if not allowed or allowed - rel.RIGHTS:
        raise ValueError("请选择授权范围")
    expires = datetime.utcnow() + timedelta(days=min(365, max(1, int(d.get("days", 30)))))
    parent = None
    if a.project != pid:
        parent = next(
            (g for g in Grant.query.filter_by(asset=a.id, target=pid) if accessible_parent(g, allowed)), None
        )
        if not parent:
            raise Forbidden("超出上级授权")
        expires = min(expires, parent.expires)
    g = Grant(
        asset=a.id,
        issuer=pid,
        target=target.id,
        rights=sorted(allowed),
        expires=expires,
        author=current_user().id,
        parent=parent.id if parent else None,
    )
    db.session.add(g)
    return audit(pid, "授予版本权限", a.id, target=target.id, rights=g.rights)


def accessible_parent(grant, allowed):
    return rel.accessible(grant) and allowed.union({"delegate"}).issubset(grant.rights)


@project_bp.post("/<int:pid>/revoke/<int:gid>")
@permission_required("ai:training:edit")
def revoke(pid, gid):
    project_for(pid, True)
    g = Grant.query.filter_by(id=gid, issuer=pid).first_or_404()
    g.revoked = True
    return audit(pid, "撤销授权", g.asset, grant=gid)


@project_bp.get("/<int:pid>/data/<int:aid>/validation/<int:position>")
@permission_required("ai:training:query")
def validation_image(pid, aid, position):
    """Fetch a single verified validation image. Never accept a client path or split."""
    project_for(pid)
    asset = rel.require(pid, aid, "download", "data")
    if asset.project != pid or not has_perm(current_user(), "ai:pipeline:query"):
        raise Forbidden("仅可使用当前项目的验证图")
    from services.validation_set import ValidationSet

    raw, path = ValidationSet(asset).image(position)
    response = send_file(io.BytesIO(raw), download_name=f"val-{aid}-{position}{path.suffix}")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@project_bp.get("/<int:pid>/download/<int:aid>")
@permission_required("ai:training:query")
def download(pid, aid):
    project_for(pid)
    a = rel.require(pid, aid, "download")
    if a.kind == "model" and current_app.config.get("EDGE_V4_PREVIEW") and not has_perm(current_user(), "ai:model:download"):
        raise Forbidden("缺少模型下载权限")
    path = rel.verify(a)
    audit(pid, "下载版本", aid)
    if a.kind == "model":
        return send_file(path, as_attachment=True, download_name=f"v{a.id}{path.suffix}")
    f = tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024)
    with zipfile.ZipFile(f, "w") as archive:
        for file in rel.root(a).rglob("*"):
            if file.is_file() and file.suffix != ".cache" and file.name != "data.yaml":
                archive.write(file, file.relative_to(rel.root(a)))
        import yaml

        archive.writestr(
            "data.yaml",
            yaml.safe_dump(dict(rel.spec(Path("."), a.info["classes"]), path="."), allow_unicode=True),
        )
    f.seek(0)
    return send_file(f, mimetype="application/zip", as_attachment=True, download_name=f"dataset-{aid}.zip")


@project_bp.get("/<int:pid>/applications")
@permission_required("ai:pipeline:query")
def applications(pid):
    from models.pipeline import AiPipelineVersion
    from models.project import Binding
    from services.project_deploy import live

    from services.application_templates import deployment_issue

    project_for(pid)

    versions = []
    for v in AiPipelineVersion.query.filter(AiPipelineVersion.version > 0).order_by(AiPipelineVersion.id.desc()):
        dag = v.dag()
        if dag.get("projectId") == pid and v.pipeline:
            versions.append(dict(id=v.id, name=v.pipeline.name, pipelineId=v.pipeline_id, version=v.version,
                                 blocked=deployment_issue(v, dag)))
    bindings = []
    for b in Binding.query.filter_by(project=pid).all():

        def status(r):
            s = live(r)
            if r:
                return dict(
                    r,
                    running=bool(s and s.running),
                    frames=s.stats.get("frames") if s else 0,
                    error=s.error if s else "",
                )

        bindings.append(
            dict(
                id=b.id,
                pipeline=b.pipeline,
                camera=b.camera,
                active=status(b.active),
                candidate=status(b.candidate),
                previous=b.previous,
            )
        )
    return ok(dict(versions=versions, bindings=bindings))


@project_bp.post("/<int:pid>/deploy")
@permission_required("ai:pipeline:edit")
def deploy(pid):
    from services.project_deploy import execute, lock

    if not has_perm(current_user(), "camera:query"):
        raise Forbidden("缺少相机访问权限")
    project_for(pid, True)
    with lock:
        outcome = execute(pid, request.json)
        audit(
            pid,
            "应用发布 / " + str(request.json.get("action"))[:12],
            version=request.json.get("version"),
            result=outcome,
        )
        return ok(outcome)


@project_bp.post("/<int:pid>/feedback")
@permission_required("ai:training:edit")
def feedback(pid):
    import uuid

    from models.project import Binding
    from services.project_deploy import live

    project_for(pid)
    d = request.json
    b = Binding.query.filter_by(project=pid, id=d["binding"]).first_or_404()
    record = b.candidate or b.active
    s = live(record)
    if not s or not s.running or not s.original_jpeg:
        raise ValueError("请先确认预览中有可用画面")
    did = int(d["datasetId"])
    access.require_owner(TrainingDataset.query.get_or_404(did))
    folder = Path(current_app.config["UPLOAD_FOLDER"]) / "datasets" / str(did)
    if (
        not (folder / ".parent.json").is_file()
        or not (folder / ".project").exists()
        or int((folder / ".project").read_text()) != pid
    ):
        raise ValueError("请选择本项目派生草稿")
    name = "review_" + uuid.uuid4().hex + ".jpg"
    (folder / "raw/images" / name).write_bytes(s.original_jpeg)
    return audit(
        pid,
        "待复核回流",
        datasetId=did,
        camera=b.camera,
        file=name,
        version=record["version"],
        frame=s.frame_seq,
        runKey=s.run_key,
    )


_BATCH = "/<int:pid>/applications/<int:app_id>/batches"


@project_bp.route(_BATCH, methods=["GET", "POST"])
@project_bp.get(_BATCH + "/<uuid:key>")
@project_bp.get(_BATCH + "/<uuid:key>/images/<int:position>")
@project_bp.post(_BATCH + "/<uuid:key>/stop")
@permission_required("ai:pipeline:edit")
def application_batches(pid, app_id, key=None, position=None):
    from services import application_batch as batch

    project_for(pid)
    user = current_user()
    if access.bridge_owner():
        raise Forbidden("请从平台登录后执行批量测试")
    versions = batch.scope(pid, app_id, user)
    if key:
        return ok(batch.detail(pid, app_id, user, key, position, request.method == "POST"))
    if request.method == "POST":
        return ok(batch.start(pid, app_id, user, versions, request.get_json(silent=True)))
    return ok(batch.options(pid, app_id, user, versions))
