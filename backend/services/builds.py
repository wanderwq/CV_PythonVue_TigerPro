"""V4 project detector runs. Clients select IDs, never file paths or commands."""
import shutil

from flask import current_app, jsonify, request
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import ImportReview, Activity, BuildRun, Grant, Release
from security import current_user, permission_required, has_perm
from models.ai_model import AiModel
from services.label_quality import inspect_release
from services import account_preview, customer_limits, releases as rel, resource_hub


def folder(run_id):
    return rel.storage().parent / "p4" / str(run_id)


def admit(org, actor, extra=0):
    limits = customer_limits.entitlement(org, actor)
    maximum = limits["GB"]
    if maximum >= 0 and account_preview.usage(org)["StorageBytes"] + extra >= maximum * 10**9:
        raise ValueError("存储空间不足，请清理文件或增加存储额度")


def available(pid, aid):
    asset = rel.require(pid, aid, "train", "data")
    labels = asset.info["classes"]
    if not 1 <= len(labels) <= 256 or len(set(labels)) != len(labels) or any(
            not s or s.strip() != s or len(s.encode()) > 256 or any(c in s for c in "\r\n\0") for s in labels):
        raise ValueError("类别须唯一且非空，最多支持 256 类")
    return asset


def version(asset):
    return dict(id=asset.id, name=asset.family, version=asset.version, digest=asset.digest,
                classes=asset.info["classes"], counts=asset.info["counts"])


def pt_source(pid, rid):
    if type(rid)!=int:
        raise ValueError("请选择已审核的 PT 版本")
    asset=rel.require(pid,rid,"train","model")
    review=ImportReview.query.filter_by(asset=rid,status="approved",digest=asset.digest).first()
    if (not review or review.author==review.reviewer or not review.report.get("ok")
            or asset.info.get("filename")!="model.pt"):
        raise ValueError("权重未通过独立审核")
    return asset


def onnx_source(pid,rid):
    if type(rid)!=int:
        raise ValueError("请选择 ONNX 版本")
    asset=rel.require(pid,rid,"use","model")
    if asset.info.get("publicId"):
        rel.require(pid, rid, "deploy", "model")
        model = rel.public_model(asset)
        if asset.info.get("filename") != "model.onnx" or model.task != "object-detection":
            raise ValueError("仅支持公共目标检测 ONNX")
        resource_hub.public_path(model)
        return asset
    review=ImportReview.query.filter_by(asset=rid,status="approved",digest=asset.digest).first()
    internal=BuildRun.query.filter_by(id=asset.info.get("build"),project=pid,state="ready").first()
    if asset.project!=pid or asset.info.get("filename")!="model.onnx" or not (
            (review and review.author!=review.reviewer and review.report.get("ok")) or
            (internal and internal.evidence.get("release")==rid and internal.evidence.get("onnx")==asset.digest
             and not internal.evidence.get("bmodel"))):
        raise ValueError("需本项目独立审核的 ONNX 或已验证的训练导出")
    return asset


def plan_for(project, body):
    if isinstance(body,dict) and body.keys()=={"onnx"}:
        a=onnx_source(project.id,body["onnx"])
        if any(r.plan.get("onnx")==a.id and r.state not in ("failed","cancelled","compile_failed")
               for r in BuildRun.query.filter_by(project=project.id)):
            raise ValueError("此版本已提交，请查看原构建记录")
        return dict(mode="import",onnx=a.id,device="cpu",target="BM1684X",epochs=0,parent=None,
                    data=dict(id=None,digest=a.digest,version=a.version,name=a.family,classes=[]))
    if not isinstance(body, dict) or body.keys() - {
        "dataset", "mode", "epochs", "optimizer", "lr", "confidence", "iou", "parent", "target", "device", "pt","size","batch","augmentation"
    }:
        raise ValueError("训练参数不合法")
    aid, parent = body.get("dataset"), body.get("parent")
    if type(aid) != int or (parent is not None and type(parent) != int):
        raise ValueError("请选择数据版本和有效的迭代起点")
    device = body.get("device","cpu")
    if device!="cpu" and (device!="gpu" or not current_app.config.get("EDGE_GPU_PREVIEW")):
        raise ValueError("所选训练卡未开放")
    if device=="gpu":
        limits=customer_limits.entitlement(project.org,current_user().id)
        if 0<=limits["Hours"]<=account_preview.usage(project.org)["Hours"]:
            raise ValueError("GPU 卡时不足")
    pt=body.get("pt")
    if pt is not None:
        if parent is not None:
            raise ValueError("迭代与 PT 权重不能同时指定")
        pt_source(project.id,pt)
    data = available(project.id, aid)
    baseline = None
    if parent is not None:
        prior = BuildRun.query.filter_by(project=project.id, org=project.org, id=parent).first()
        if not prior or prior.plan.get("onnx") or not prior.evidence.get("release"):
            raise ValueError("迭代起点不可用")
        previous = available(project.id, prior.plan["data"]["id"])
        if previous.info["classes"] != data.info["classes"]:
            raise ValueError("迭代须保持类别和顺序一致")
        baseline = prior.evidence["release"]
    mode = body.get("mode", "recommended")
    target = body.get("target", "BM1684X")
    if mode not in ("recommended", "custom", "expert") or target not in ("BM1684X", "ONNX"):
        raise ValueError("请选择受支持的训练模式和目标")
    epochs = 3 if mode == "recommended" else body.get("epochs")
    if type(epochs) != int or not 1 <= epochs <= 300:
        raise ValueError("训练轮数须为 1 至 300 的整数")
    options = dict(optimizer="SGD", lr=0.01, confidence=0.25, iou=0.45)
    if mode == "expert":
        options.update({k: body[k] for k in options if k in body})
    if options["optimizer"] not in ("SGD", "AdamW"):
        raise ValueError("优化器不支持")
    for key, upper in (("lr", .1), ("confidence", .99), ("iou", .99)):
        v = options[key]
        if type(v) not in (int, float) or not .00001 <= v <= upper:
            raise ValueError("学习率或阈值超出范围")
    size,batch,aug = (body.get("size",640),body.get("batch",2),body.get("augmentation","standard")) if mode=="expert" else (640,2,"standard")
    if type(size)!=int or type(batch)!=int or size not in (320,416,512,640) or batch not in (2,4,8) or aug not in ("off","standard","strong"):
        raise ValueError("训练尺寸、批大小或增强策略无效")
    return dict(data=version(data), parent=parent, baseline=baseline, mode=mode, epochs=epochs,
                target=target, size=size, device=device, pt=pt, batch=batch, augmentation=aug, **options)


def view(row):
    return {k: getattr(row, k) for k in ("id","state","command","plan","evidence","epoch","error")} | {
        "created": row.created.isoformat() + "Z", "updated": row.updated.isoformat() + "Z"}


def record(row, action):
    db.session.add(Activity(project=row.project, author=current_user().id, action="训练构建 · " + action,
                            info={"run": row.id}))
    db.session.commit()
    return jsonify(code=0, data=view(row))


def attach_builds(bp, project_for):
    def scope(pid, write=False):
        resource_hub.enabled(write)
        p = project_for(pid, write)
        if not current_app.config.get("EDGE_P4_PREVIEW") or not p.org:
            raise Forbidden("请在开放训练的客户项目中操作")
        return p

    @bp.get("/<int:pid>/builds/quality/<int:aid>")
    @permission_required("ai:training:list")
    def training_quality(pid, aid):
        scope(pid)
        asset = available(pid, aid)
        report = inspect_release(asset)
        report["canCopy"] = "copy" in rel.rights(pid, asset)
        return resource_hub.ok(report)

    @bp.get("/<int:pid>/builds/quality/<int:aid>/<split>/<int:position>")
    @permission_required("ai:training:query")
    def training_sample(pid, aid, split, position):
        from services.label_quality import release_preview
        scope(pid)
        response = resource_hub.ok(release_preview(available(pid, aid), split, position))
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @bp.get("/<int:pid>/builds/model/<int:mid>")
    @permission_required("ai:model:list")
    def model_entry(pid, mid):
        p = scope(pid)
        if not has_perm(current_user(), "ai:training:list"):
            raise Forbidden("请申请项目训练与构建权限")
        model = AiModel.query.filter_by(id=mid, status="0", task="object-detection").first_or_404()
        if not model.in_catalog and model.work_org != p.org:
            raise Forbidden("请选择当前组织的模型")
        from services.model_paths import resolve_managed_model_path
        path = resolve_managed_model_path(current_app.config["UPLOAD_FOLDER"], model.file_path)
        if not path or path.suffix.lower() not in (".pt", ".onnx") or not path.is_file():
            raise ValueError("需要可用的单文件 PT 或 ONNX 目标检测模型")
        digest = rel.sha(path)
        candidates = Release.query.filter_by(kind="model", digest=digest)
        if model.in_catalog:
            candidates = candidates.filter_by(project=0, source=mid)
        else:
            candidates = candidates.filter_by(project=pid)
        fallback = None
        for asset in candidates.order_by(Release.id.desc()):
            if model.in_catalog and asset.info.get("publicId") != mid:
                continue
            try:
                if path.suffix.lower() == ".pt":
                    pt_source(pid, asset.id)
                else:
                    rel.require(pid, asset.id, "deploy", "model")
                    if asset.info.get("publicId"):
                        onnx_source(pid, asset.id)
                    from services.publications import dependency
                    try:
                        dependency(pid, p.org, asset.id)
                        return resource_hub.ok(dict(action="wizard", release=asset.id))
                    except ValueError:
                        onnx_source(pid, asset.id)
                fallback = dict(action="build", release=asset.id)
            except (Forbidden, ValueError, OSError):
                continue
        if fallback:
            return resource_hub.ok(fallback)
        return resource_hub.ok(dict(action="grant" if model.in_catalog else "review"))

    @bp.get("/<int:pid>/builds")
    @permission_required("ai:training:list")
    def builds(pid):
        p = scope(pid)
        grants = db.session.query(Grant.asset).filter_by(target=pid)
        datasets = Release.query.filter(Release.kind=="data",
                                        (Release.project==pid) | Release.id.in_(grants)).all()
        options = []
        for a in datasets:
            try:
                options.append(version(available(pid, a.id)))
            except (Forbidden, ValueError):
                continue
        scoped = BuildRun.query.filter_by(project=pid, org=p.org)
        runs = scoped.order_by(BuildRun.id.desc()).limit(100).all()
        run_id = request.args.get("run", type=int)
        if run_id and 0 < run_id < 2**63 and all(r.id != run_id for r in runs):
            older = scoped.filter_by(id=run_id).first()
            if older:
                runs.append(older)
        pts,onnx=[],[]
        for asset in Release.query.filter(Release.kind=="model",(Release.project==pid)|Release.id.in_(grants)):
            if asset.info.get("filename")=="model.onnx":
                try:
                    onnx_source(pid,asset.id)
                    onnx.append(dict(id=asset.id,name=asset.family,version=asset.version,publicId=asset.info.get("publicId")))
                except (Forbidden,ValueError):
                    pass
            if asset.info.get("filename")!="model.pt":
                continue
            try:
                pt_source(pid,asset.id)
                pts.append(dict(id=asset.id,name=asset.family,version=asset.version))
            except (Forbidden,ValueError):
                continue
        catalog = []
        if has_perm(current_user(), "ai:model:list"):
            for m in AiModel.query.filter(AiModel.in_catalog, AiModel.task=="object-detection",
                                          AiModel.file_path.ilike("%.onnx")).order_by(AiModel.id):
                catalog.append(dict(id=m.id,name=m.model_name,category=m.category,key=m.model_key))
        return jsonify(code=0,data=dict(datasets=options,onnx=onnx,weights=pts,catalog=catalog,gpu=bool(current_app.config.get("EDGE_GPU_PREVIEW")),
                                        runs=[view(r) for r in runs]))

    @bp.post("/<int:pid>/builds")
    @permission_required("ai:training:add")
    def enqueue_build(pid):
        p = scope(pid, True)
        plan = plan_for(p, request.get_json(silent=True))
        actor = current_user().id
        admit(p.org, actor, 100_000_000)
        if not plan.get("onnx") and inspect_release(available(pid, plan["data"]["id"]))["errors"]:
            raise ValueError("训练数据未通过质量检查，请修复并发布新版本")
        row = BuildRun(project=pid, org=p.org, author=actor, plan=plan)
        db.session.add(row)
        db.session.flush()
        return record(row, "提交")

    @bp.post("/<int:pid>/builds/<int:rid>/control")
    @permission_required("ai:training:edit")
    def control_build(pid, rid):
        p = scope(pid, True)
        q = BuildRun.query.filter_by(org=p.org, project=pid, id=rid)
        row = q.first()
        from services.customer_policy import profile
        policy = profile()
        if not row or (policy and not policy["manager"] and row.author != current_user().id):
            raise Forbidden("无任务权限")
        body = request.get_json(silent=True)
        action = body.get("action") if isinstance(body, dict) else None
        state = row.state
        if action == "cancel" and state in ("queued", "paused"):
            change = dict(state="cancelled", evidence={})
        elif state == "training" and not row.plan.get("onnx") and not row.evidence.get("best") and (action == "cancel" or (
                action == "pause" and row.epoch + 1 < row.plan["epochs"])):
            change = dict(command=action)
        elif (action == "resume" and state == "paused") or (
                action == "retry" and state in ("failed", "compile_failed")):
            if row.plan.get("onnx"):
                onnx_source(pid,row.plan["onnx"])
            else:
                available(pid, row.plan["data"]["id"])
            admit(p.org, current_user().id, 50_000_000)
            change = dict(state="queued", error="")
        else:
            raise ValueError("此状态不支持该操作")
        if not q.filter_by(state=state, command="").update(change, synchronize_session=False):
            raise ValueError("任务已变化，请刷新")
        result = record(row, action)
        if row.state == "cancelled":
            shutil.rmtree(folder(row.id), ignore_errors=True)
        return result
