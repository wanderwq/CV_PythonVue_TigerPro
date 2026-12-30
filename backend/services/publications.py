"""Freeze an EVA revision with its verified SE7 build and task field contract."""
import json

from flask import current_app, jsonify, request
from werkzeug.exceptions import Forbidden, Conflict
from sqlalchemy.exc import IntegrityError

from extensions import db
from models.pipeline import AiApplicationInfo, AiPipeline, AiPipelineVersion
from models.project import Activity, AppPublication, BuildRun, Project, ControlRecord
from services import app_capabilities as caps, customer_policy
from security import current_user, permission_required, has_perm
from services import builds, packing_sop, releases as rel, resource_hub
from services.account_preview import model_identity
from services.pipeline_schema import validate_dag

SUPPORTED = {"source.rtsp", "detect.yolo", "logic.alert", "logic.classes",
             "sink.db", "sink.overlay"}
REGIONS = ["full","left","right","top","bottom"]
RUNTIME = caps.YOLO


def defaults(confidence=50):
    return dict(Confidence=dict(Default=confidence, Min=1, Max=100, Editable=True),
                Interval=dict(Default=30, Min=0, Max=86400, Editable=True),
                Region=dict(Default="full", Options=REGIONS, Editable=True))


ADVANCED = dict(MinFrames=300, Duration=3600, MinObjects=300, TrackAge=300, LineY=100, MinArea=100, Mode=4)


def validate_fields(fields):
    if not isinstance(fields, dict) or fields.keys() - {"Advanced"} != defaults().keys():
        raise ValueError("应用参数字段无效")
    advanced = fields.get("Advanced", {})
    if not isinstance(advanced,dict) or advanced.keys()-ADVANCED.keys():
        raise ValueError("不支持的现场参数")
    for key, rule in {**fields, **advanced}.items():
        if key == "Advanced":
            continue
        if not isinstance(rule, dict) or rule.keys() != defaults().get(key,defaults()["Interval"]).keys() or type(rule["Editable"]) != bool:
            raise ValueError("参数结构无效")
        if key == "Region":
            options = rule["Options"]
            if (not isinstance(options, list) or any(v not in REGIONS+["polygon"] for v in options)
                    or "polygon" in options and (not rule["Editable"] or rule["Default"]=="polygon")
                    or len(set(options)) != len(options) or rule["Default"] not in options):
                raise ValueError("检测区域的默认值须在可选范围内")
        else:
            spec = defaults().get(key,dict(Min=int(key in {"MinFrames","MinObjects","Mode","TrackAge"}),Max=ADVANCED.get(key)))
            if (any(type(rule[k]) != int for k in ("Min","Max","Default")) or
                    not spec["Min"] <= rule["Min"] <= rule["Default"] <= rule["Max"] <= spec["Max"]):
                raise ValueError("默认值必须在许可的整数范围内")


PRESETS = {"detect": "目标检测", "line": "越线提醒", "crowd": "聚集提醒", "count": "目标计数",
           "packing": "包装齐套 SOP"}


def template_fields(preset):
    if not isinstance(preset, str) or preset not in PRESETS:
        raise ValueError("请选择有效模板")
    fields = defaults()
    if preset == "packing":
        fields["Region"] = dict(Default="full", Editable=False, Options=["full"])
        fields["Interval"] = dict(Default=0, Editable=False, Min=0, Max=0)
    elif preset != "detect":
        mode = {"line": 2, "crowd": 3, "count": 4}[preset]
        advanced = dict(Mode=dict(Min=1, Max=4, Default=mode, Editable=True))
        if preset == "line":
            advanced["LineY"] = dict(Min=0, Max=100, Default=50, Editable=True)
        if preset == "crowd":
            advanced["MinObjects"] = dict(Min=1, Max=300, Default=3, Editable=True)
        fields["Advanced"] = advanced
    return fields


def _draft(org, pid, vid):
    return ControlRecord.query.filter_by(org=org, project=pid, kind="app-draft", subject=str(vid)).first()


def _new_draft(org, pid, vid, fields, sop=None, verification=None):
    validate_fields(fields)
    db.session.add(ControlRecord(org=org, project=pid, kind="app-draft", subject=str(vid),
                                 actor=current_user().id, data=dict(fields=fields, generation=1, sop=sop, verification=verification)))


def _verification(pub, review, draft):
    if pub:
        return pub.manifest.get("review")
    if review and (review.data.get("state") == "pending" or not draft):
        return review.data.get("verification")
    return draft.data.get("verification") if draft else None


def _sop(pub, review, draft):
    if pub:
        return pub.manifest.get("sop")
    if review and (review.data.get("state") == "pending" or not draft):
        return review.data.get("sop")
    return draft.data.get("sop") if draft else None


def _packing(v):
    return getattr(v.pipeline.application, "template_id", None) == "packing"


def _fields(v, pub, review, draft):
    if pub:
        return pub.manifest["fields"]
    if review and review.data.get("state") == "pending":
        return review.data["fields"]
    if draft:
        return draft.data["fields"]
    if review:
        return review.data["fields"]
    conf = next((n.get("config", {}).get("conf", .5) for n in v.dag().get("nodes", [])
                 if n.get("type") == "detect.yolo"), .5)
    return defaults(max(1, round(conf * 100)))


def inherit_fields(source, target, original, source_id):
    """Copy the selected revision's task contract, never its approval or digest."""
    pid, org = target.dag().get("projectId"), original.work_org
    if not pid or not org or not current_app.config.get("EDGE_P5_PREVIEW"):
        return
    if source_id is not None:
        if type(source_id) != int:
            raise Forbidden("来源版本无效")
        source = original.versions.filter_by(id=source_id).first()
    if not source or source.pipeline_id != original.id or source.dag().get("projectId") != pid:
        raise Forbidden("来源版本不属于当前项目应用")
    db.session.flush()
    pub = AppPublication.query.filter_by(org=org, project=pid, revision=source.id).first()
    review = ControlRecord.query.filter_by(org=org, project=pid, kind="app-review", subject=str(source.id)).first()
    draft = _draft(org, pid, source.id)
    _new_draft(org, pid, target.id, _fields(source, pub, review, draft), _sop(pub, review, draft), _verification(pub, review, draft))


def dependency(pid, org, rid):
    if type(rid) != int:
        raise ValueError("未绑定项目模型版本")
    asset = rel.require(pid, rid, kind="model")
    if asset.project != pid:
        builds.onnx_source(pid, rid)
    run = BuildRun.query.filter_by(id=asset.info.get("build"), org=org, project=pid, state="ready").first()
    if not run or not run.evidence.get("bmodel"):
        run=next((r for r in BuildRun.query.filter_by(org=org,project=pid,state="ready").order_by(BuildRun.id)
                  if r.plan.get("onnx")==rid and r.evidence.get("bmodel")),None)
        if run:
            builds.onnx_source(pid,rid)
    if not run or not run.evidence.get("bmodel"):
        raise ValueError("请先完成 BM1684X FP16 构建")
    e = run.evidence
    if (e["release"] != rid or e["onnx"] != asset.digest or e["chip"] != "BM1684X"
            or e["precision"] != "FP16" or e["decoder"] != "yolo11-xywh"
            or not run.plan.get("onnx") and asset.info["classes"] != run.plan["data"]["classes"]):
        raise ValueError("模型版本、标签或芯片证据不一致")
    rel.verify(asset)
    path = builds.folder(run.id)/"det.bmodel"
    if path.is_symlink() or not path.is_file() or rel.sha(path) != e["bmodel"]:
        raise ValueError("芯片构建文件缺失或已改变")
    return dict(id=rid, model=model_identity(asset), version=asset.version, digest=asset.digest,
                build=run.id, bmodel=e["bmodel"], precision=e["precision"], decoder=e["decoder"],
                labels=run.plan["data"]["classes"], input=e["input"], output=e["output"], compiler=e["compiler"])


def indicator(pid, rid):
    nodes = []
    for i,(name,kind,config) in enumerate([
        ("camera","source.rtsp",{"cameraId":1}), ("lamp","detect.yolo",{"releaseId":rid,"conf":.5,"sampleFps":5}),
        ("event","logic.alert",{"persist":True,"ruleIds":[]}), ("overlay","sink.overlay",{}),
        ("record","sink.db",{})]):
        nodes.append(dict(id=name,type=kind,config=config,position=dict(x=40+min(i,3)*365,y=50 if i==3 else 200)))
    return dict(projectId=pid,nodes=nodes,edges=[["camera","lamp"],["lamp","event"],
                                                ["event","overlay"],["event","record"]])


def inspect_version(p, v, fields, sop=None, verification=None):
    app, graph = v.pipeline, v.dag()
    issues, deps, nodes = [], {}, []
    if app.status != "0" or v.version < 1:
        issues.append("请先启用应用并保存 EVA 版本")
    if not app.application or app.application.chip != "BM1684X":
        issues.append("应用目标芯片须为 BM1684X")
    try:
        norm = validate_dag(graph, phase=3)
    except (TypeError, KeyError, ValueError) as exc:
        return None, ["编排校验失败 · "+str(exc)]
    for key in norm["order"]:
        n = norm["nodes"][key]
        kind, cfg = n["type"], n["config"]
        # Keep the executable subset separate from the redacted commercial topology.
        config_keys = {
            "detect.yolo": ("releaseId","nms","sampleFps"),
            "logic.alert": ("persist","region","classes"),
            "logic.classes": ("classes","labels"),
            "track.bytetrack": ("maxAge",),
        }
        config = {k:cfg[k] for k in config_keys.get(kind,()) if k in cfg}
        if kind == "source.rtsp":
            config["camera"] = "task"
        if kind == "detect.yolo":
            config.update(confidenceField="Confidence", regionField="Region")
        if kind == "logic.alert":
            config["intervalField"] = "Interval"
        nodes.append(dict(id=key,type=kind,config=config))
        if kind not in SUPPORTED:
            issues.append(f"{key} · {kind} 暂无 SE7 运行实现")
        elif kind == "detect.yolo":
            if cfg.get("tiled"):
                issues.append(f"{key} · 边缘端暂不支持图像切分")
            try:
                dep = dependency(p.id, p.org, cfg.get("releaseId"))
                deps[dep["id"]] = dep
            except (ValueError, OSError, Forbidden) as exc:
                issues.append(f"{key} · "+(str(exc) if isinstance(exc, ValueError) else "模型不可访问或授权无效"))
        elif kind == "logic.alert" and cfg.get("ruleIds"):
            issues.append(f"{key} · 不能在盒子上引用云端告警规则")
        if not norm["outAdj"][key] and not kind.startswith("sink."):
            issues.append(f"{key} · 分支缺少输出节点")
    if not deps:
        issues.append("至少需要一个已校验的 YOLO11 检测模型")
    validate_fields(fields)
    if _packing(v) and not issues:
        try:
            packing_sop.verify_graph(sop, fields, nodes, deps)
        except ValueError as exc:
            issues.append(str(exc))
    elif not _packing(v) and sop is not None:
        issues.append("当前应用未使用包装齐套模板")
    if not issues:
        from services.v5_execution import diagnose
        issues.extend(diagnose(nodes, norm["edges"], deps.values(), fields))
    if issues:
        return None, issues
    manifest = dict(schema=1, app=f"p5-{app.id}", name=app.name, version=v.version, project=p.id, org=p.org,
                revision=v.id, chip="BM1684X", runtime=RUNTIME, camera="task", fields=fields,
                parameters=dict(Confidence=dict(type="integer",unit="%",description="保留达到此置信度的检测结果"),
                                Interval=dict(type="integer",unit="s",description="同一任务的最短告警间隔"),
                                Region=dict(type="enum",description="在所选画面区域检测目标")),
                graphDigest=rel.fingerprint(graph), graph=dict(nodes=nodes,edges=[list(e) for e in norm["edges"]]),
                dependencies=list(deps.values()), models=sorted({d["model"] for d in deps.values()}))
    if _packing(v):
        manifest.update(runtime=packing_sop.CUSTOM if sop["schema"]==2 else packing_sop.RUNTIME, sop=sop)
        manifest["parameters"]["Interval"]["description"] = "工序异常独立提醒"
        manifest["parameters"]["Region"]["description"] = "在盒端按工位标定"
    if verification is not None:
        if not current_app.config.get("EDGE_P6_PREVIEW"):
            return None, ["当前环境未启用盒端复核"]
        try:
            caps.bind_review(manifest, verification)
        except ValueError as exc:
            return None, [str(exc)]
    return manifest, []


def checked(pub):
    if not pub or rel.fingerprint(pub.manifest) != pub.digest:
        raise ValueError("发布清单不可用")
    m = pub.manifest
    caps.validate_manifest(m)
    for d in m["dependencies"]:
        if dependency(pub.project,pub.org,d["id"]) != d:
            raise ValueError("发布依赖已变化")
    return m


def contract(pub):
    return dict(Digest=pub.digest, Runtime=pub.manifest["runtime"], **pub.manifest["fields"])


def catalog(org, pid):
    apps = []
    for pub in AppPublication.query.filter_by(project=pid, org=org).order_by(AppPublication.id):
        app = db.session.get(AiPipeline, pub.pipeline)
        v = db.session.get(AiPipelineVersion, pub.revision)
        if (not app or app.work_org != org or app.status != "0" or not v
                or rel.fingerprint(v.dag()) != pub.manifest["graphDigest"]):
            continue
        try:
            m = checked(pub)
        except (ValueError,OSError,Forbidden):
            continue
        apps.append(dict(ID=m["app"], Name=m["name"], Version=pub.version, Models=m["models"],
                         Chip=m["chip"], Contract=contract(pub), Sample=False))
    return apps


def preflight_actions(p, v, issues):
    """Return links only to resources within the selected project's current grants."""
    if not issues:
        return []
    items = []
    for n in v.dag().get("nodes", []):
        node = n.get("id")
        if not node or not any(issue.startswith(str(node)+" · ") for issue in issues):
            continue
        rid = n.get("config", {}).get("releaseId")
        if n.get("type") == "detect.yolo" and type(rid) == int:
            try:
                asset = rel.require(p.id, rid, "use", "model")
                if asset.project != p.id:
                    rel.require(p.id, rid, "deploy", "model")
            except Forbidden:
                items.append(dict(kind="grant", node=node))
            else:
                try:
                    builds.onnx_source(p.id, rid)
                    items.append(dict(kind="build", node=node, model=rid))
                except (Forbidden, ValueError, OSError):
                    pass
        items.append(dict(kind="edit", node=node))
    if not items:
        items.append(dict(kind="edit"))
    return items


def attach_publications(bp, project_for):
    def scope(pid, write=False):
        resource_hub.enabled(write)
        p = project_for(pid, write)
        if not current_app.config.get("EDGE_P5_PREVIEW") or not p.org or not has_perm(current_user(),"ai:pipeline:query"):
            raise Forbidden("请选择可访问的客户项目")
        return p

    def revision(p, vid):
        if type(vid) != int:
            raise Forbidden("应用版本无效")
        query = AiPipelineVersion.query.filter_by(id=vid)
        if request.method == "PUT" or request.endpoint.endswith((".review_release", ".publish_application")):
            query = query.with_for_update()
        v = query.first()
        if not v or not v.pipeline or v.pipeline.work_org != p.org or v.dag().get("projectId") != p.id:
            raise Forbidden("应用版本不属于当前项目")
        return v

    def review_for(p,vid):
        return ControlRecord.query.filter_by(org=p.org,project=p.id,kind="app-review",subject=str(vid)).first()

    def wizard_for(p):
        uid = current_user().id
        return ControlRecord.query.filter_by(org=p.org, project=p.id, kind="wizard-draft",
                                              actor=uid, subject=str(uid)).first()

    def write_wizard(p, generation, value):
        row = wizard_for(p)
        stale = "此向导已在其他窗口更新，请重新加载草稿"
        if type(generation) != int or generation != (row.data["generation"] if row else 0):
            raise Conflict(stale)
        data = dict(generation=generation+1, value=value)
        if row:
            if ControlRecord.query.filter_by(id=row.id, data=row.data).update(
                    dict(data=data), synchronize_session=False) != 1:
                raise Conflict(stale)
        else:
            uid = current_user().id
            db.session.add(ControlRecord(org=p.org, project=p.id, kind="wizard-draft",
                                         actor=uid, subject=str(uid), data=data))
            try:
                db.session.flush()
            except IntegrityError as exc:
                db.session.rollback()
                raise Conflict(stale) from exc
        return data

    @bp.put("/<int:pid>/publications/wizard")
    @permission_required("ai:pipeline:edit")
    def save_wizard(pid):
        p = scope(pid, True)
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {"generation", "value"}:
            raise ValueError("无效的向导草稿")
        value = body["value"]
        if value is not None:
            if not isinstance(value, dict) or set(value) != {"model", "name", "preset"}:
                raise ValueError("向导草稿信息不完整")
            template_fields(value["preset"])
            if not isinstance(value["name"], str) or len(value["name"]) > 80 or not value["name"].isprintable():
                raise ValueError("请输入 80 字以内的应用名称")
            model = value["model"]
            if model is not None:
                if type(model) != int:
                    raise ValueError("模型版本无效")
                rel.require(pid, model, "use", "model")
                runs = BuildRun.query.filter_by(org=p.org, project=pid, state="ready")
                run = next((r for r in runs if r.evidence.get("release")==model and r.evidence.get("bmodel")), None)
                if not run:
                    raise ValueError("请选择已构建的本项目模型")
                if run.plan.get("onnx"):
                    builds.onnx_source(pid, model)
        data = write_wizard(p, body["generation"], value)
        db.session.commit()
        return resource_hub.ok(data)

    def verify_generation(p, v, body):
        draft = _draft(p.org, p.id, v.id)
        if ("generation" not in body and not _packing(v) and body.get("verification") is None
                and not (draft and draft.data.get("verification"))):
            return  # Legacy clients submit the explicit, preflighted field contract.
        if (type(body.get("generation")) != int or body["generation"] != (draft.data["generation"] if draft else 0)
                or draft and (body.get("fields") != draft.data["fields"]
                              or body.get("verification") != draft.data.get("verification")
                              or body.get("sop") != draft.data.get("sop"))):
            raise Conflict("草稿已更改，请刷新后重新预检")

    @bp.put("/<int:pid>/publications/<int:vid>/draft")
    @permission_required("ai:pipeline:edit")
    def save_draft(pid, vid):
        p = scope(pid, True)
        v = revision(p, vid)
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or type(body.get("generation")) != int:
            raise ValueError("请提供草稿版本")
        validate_fields(body.get("fields"))
        sop = body.get("sop")
        verification = body.get("verification")
        if verification is not None:
            if _packing(v) or not current_app.config.get("EDGE_P6_PREVIEW"):
                raise ValueError("当前应用不支持附加复核")
            caps.verifier(p.org, p.id, verification)
        if _packing(v):
            packing_sop.validate(sop, body["fields"], draft=True)
        elif sop is not None:
            raise ValueError("当前应用未使用包装齐套模板")
        review = review_for(p, vid)
        if AppPublication.query.filter_by(revision=vid).first() or review and review.data["state"] == "pending":
            raise Conflict("该版本已发布或送审，请刷新查看")
        row = _draft(p.org, pid, vid)
        generation = body["generation"]
        stale = "草稿已在其他窗口更新，请刷新核对后重试"
        if generation != (row.data["generation"] if row else 0):
            raise Conflict(stale)
        try:
            if row:
                data = dict(fields=body["fields"], generation=generation + 1, sop=sop, verification=verification)
                if ControlRecord.query.filter_by(id=row.id, data=row.data).update(
                        dict(data=data, actor=current_user().id), synchronize_session=False) != 1:
                    raise Conflict(stale)
            else:
                _new_draft(p.org, pid, vid, body["fields"], sop, verification)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise Conflict(stale)
        return resource_hub.ok(dict(generation=generation + 1))

    @bp.post("/<int:pid>/publications/<int:vid>/review")
    @permission_required("ai:pipeline:edit")
    def review_release(pid,vid):
        p=scope(pid,True)
        v=revision(p,vid)
        if AppPublication.query.filter_by(revision=vid).first():
            raise ValueError("版本已发布")
        body=request.get_json(silent=True)
        if not isinstance(body,dict):
            raise ValueError("请求格式无效")
        row=review_for(p,vid)
        actor=current_user().id
        action=body.get("action")
        if action=="reject" and customer_policy.profile() and not customer_policy.manager():
            raise Forbidden("请由企业管理员确认或退回")
        if action=="submit":
            if row and row.data["state"]=="pending":
                raise ValueError("此版本已送审")
            verify_generation(p, v, body)
            manifest,issues=inspect_version(p,v,body.get("fields"),body.get("sop"),body.get("verification"))
            if issues or rel.fingerprint(manifest)!=body.get("digest"):
                raise ValueError("请重新预检后送审")
            if not row:
                row=ControlRecord(org=p.org,project=pid,kind="app-review",subject=str(vid))
                db.session.add(row)
            row.actor=actor
            row.data=dict(fields=body["fields"],digest=body["digest"],state="pending",sop=body.get("sop"),verification=body.get("verification"))
        elif action in ("withdraw","reject"):
            if not row or row.data["state"]!="pending" or body.get("digest")!=row.data["digest"]:
                raise ValueError("送审记录已变化")
            if action=="withdraw" and row.actor!=actor or action=="reject" and row.actor==actor:
                raise Forbidden("仅提交人可以撤回，退回需要独立审核人")
            note=resource_hub.text(body.get("note"),200)
            row.data=dict(row.data,state="rejected" if action=="reject" else "withdrawn",note=note,reviewer=actor)
        else:
            raise ValueError("无效操作")
        db.session.add(Activity(project=pid,author=actor,action="应用审核 · "+action,
                      info=dict(revision=vid,digest=row.data["digest"],note=row.data.get("note"))))
        db.session.commit()
        return resource_hub.ok(True)

    @bp.get("/publication-projects")
    @permission_required("ai:pipeline:query")
    def publication_projects():
        if not current_app.config.get("EDGE_P5_PREVIEW"):
            raise Forbidden("应用发布功能未启用")
        resource_hub.enabled()
        user = current_user()
        items = []
        for p in Project.query.filter(Project.org.isnot(None)).order_by(Project.id):
            try:
                project_for(p.id)
            except Forbidden:
                continue
            items.append(dict(id=p.id,org=p.org,name=p.name,manage=user.is_admin or user.id==p.owner or bool(customer_policy.profile(user))))
        return resource_hub.ok(items)

    @bp.get("/<int:pid>/publications")
    @permission_required("ai:pipeline:query")
    def publications(pid):
        p = scope(pid)
        rows, models = [], []
        for run in BuildRun.query.filter_by(org=p.org,project=pid,state="ready").order_by(BuildRun.id.desc()):
            if run.evidence.get("bmodel"):
                e = run.evidence
                try:
                    if run.plan.get("onnx"):
                        builds.onnx_source(pid, e["release"])
                except (Forbidden, ValueError):
                    continue
                try:
                    asset = rel.require(pid, e["release"], "use", "model")
                except Forbidden:
                    continue
                source = "平台授权" if asset.project == 0 else "项目授权" if asset.project != pid else "本项目"
                models.append(dict(id=e["release"],build=run.id,version=e["version"],labels=run.plan["data"]["classes"],
                                   name=asset.info.get("name"),source=source,expires=caps.resource_deadline(pid,e["release"])))
        for v in (AiPipelineVersion.query.join(AiPipeline).filter(AiPipeline.work_org==p.org)
                  .order_by(AiPipelineVersion.id.desc())):
            dag = v.dag()
            if dag.get("projectId") != pid:
                continue
            pub = AppPublication.query.filter_by(revision=v.id,project=pid,org=p.org).first()
            draft = _draft(p.org, pid, v.id)
            review=review_for(p,v.id)
            detectors = [n.get("config", {}).get("releaseId") for n in dag.get("nodes", [])
                         if n.get("type") == "detect.yolo"]
            rows.append(dict(review=dict(review.data,actor=review.actor,mine=review.actor==current_user().id) if review else None,id=v.id, app=v.pipeline_id,name=pub.manifest["name"] if pub else v.pipeline.name,
                             version=v.version, active=v.pipeline.status=="0", mine=v.pipeline.create_by==current_user().id,
                             chip=pub.manifest["chip"] if pub else None,
                             digest=pub.digest if pub else None,
                             verification=_verification(pub,review,draft), sop=_sop(pub,review,draft), detectors=detectors, model=detectors[0] if len(detectors)==1 else None,
                             generation=draft.data["generation"] if draft else 0, fields=_fields(v,pub,review,draft)))
        own = wizard_for(p) if has_perm(current_user(), "ai:pipeline:edit") else None
        return resource_hub.ok(dict(versions=rows, models=models,
                                    reviewers=caps.choices(p.org, pid) if current_app.config.get("EDGE_P6_PREVIEW") else [],
                                    direct=resource_hub.platform() or customer_policy.manager(),
                                    wizard=own.data if own else dict(generation=0, value=None)))

    @bp.get("/<int:pid>/publications/available")
    @permission_required("ai:pipeline:query")
    def available_apps(pid):
        from services.account_preview import account_info, catalog
        p = scope(pid)
        account_info(p.org, pid, project_for)
        if not has_perm(current_user(), "ai:edge:list") or not has_perm(current_user(), "ai:edge:deliver"):
            raise Forbidden("当前账号没有下发权限")
        items = []
        for a in catalog(p.org, pid):
            if not a.get("Contract"):
                continue
            try:
                cap = caps.describe(a)
            except ValueError:
                continue
            mine = bool(a.get("Mix") and ControlRecord.query.filter_by(
                org=p.org, project=pid, kind="mixed-release", subject=a["ID"], actor=current_user().id).first())
            items.append(dict(a, Capabilities=cap, Mine=mine))
        return resource_hub.ok(items)

    @bp.post("/<int:pid>/publications/indicator")
    @permission_required("ai:pipeline:edit")
    def create_indicator(pid):
        p = scope(pid,True)
        body = request.get_json(silent=True)
        if not isinstance(body,dict):
            raise ValueError("请提供应用信息")
        if "wizardGeneration" in body:
            write_wizard(p, body["wizardGeneration"], None)
        name = resource_hub.text(body.get("name"),80)
        rid = body.get("model")
        dep = dependency(pid,p.org,rid)
        preset = body.get("preset", "detect")
        fields = template_fields(preset)
        sop = body.get("sop")
        if preset == "packing":
            if sop is None:
                sop = packing_sop.initial(dep["labels"])
            packing_sop.validate(sop, fields, draft=True, classes=dep["labels"])
        elif sop is not None:
            raise ValueError("请先选择包装齐套模板")
        graph = indicator(pid,rid)
        validate_dag(graph,phase=3)
        app = AiPipeline(name=name,current_version=1,work_org=p.org,create_by=current_user().id)
        app.application = AiApplicationInfo(chip="BM1684X",template_id=preset)
        v = AiPipelineVersion(version=1,dag_json=json.dumps(graph,ensure_ascii=False),remark=PRESETS[preset])
        app.versions.append(v)
        db.session.add(app)
        db.session.flush()
        _new_draft(p.org, pid, v.id, fields, sop)
        db.session.commit()
        return resource_hub.ok(v.id)

    @bp.post("/<int:pid>/publications/<int:vid>/check")
    @permission_required("ai:pipeline:query")
    def preflight(pid, vid):
        p = scope(pid)
        v = revision(p,vid)
        body = request.get_json(silent=True)
        pub = AppPublication.query.filter_by(revision=vid).first()
        if pub:
            try:
                m = checked(pub)
                if not v.pipeline or v.pipeline.status!="0" or rel.fingerprint(v.dag())!=m["graphDigest"]:
                    raise ValueError("应用停用或编排已变化")
                issues = []
            except (ValueError,OSError,Forbidden):
                m, issues = pub.manifest, ["已发布版本停用或依赖校验失败，暂停新下发"]
                # Diagnose individual dependencies against current grants, without
                # updating or accepting the frozen manifest on failure.
                for node in v.dag().get("nodes", []):
                    if node.get("type") != "detect.yolo":
                        continue
                    try:
                        dependency(p.id, p.org, node.get("config", {}).get("releaseId"))
                    except (ValueError, OSError, Forbidden) as exc:
                        detail = str(exc) if isinstance(exc, ValueError) else "模型不可访问或授权无效"
                        issues.append(f"{node.get('id')} · {detail}")
        else:
            if not isinstance(body, dict):
                raise ValueError("请提供应用参数")
            m, issues = inspect_version(p,v,body.get("fields"),body.get("sop"),body.get("verification"))
        return resource_hub.ok(dict(issues=issues,manifest=m,
                                    capabilities=caps.describe(dict(ID=m["app"], Chip=m["chip"], Models=m["models"],
                                                                    Contract=dict(Runtime=m["runtime"]))) if m and not issues else None,
                                    digest=rel.fingerprint(m) if m else None,
                                    actions=preflight_actions(p,v,issues)))

    @bp.post("/<int:pid>/publications/<int:vid>/publish")
    @permission_required("ai:pipeline:edit")
    def publish_application(pid, vid):
        p = scope(pid,True)
        v = revision(p,vid)
        body = request.get_json(silent=True)
        if not isinstance(body,dict) or body.keys()-{"generation", "sop", "verification"}!={"fields","digest"}:
            raise ValueError("请先预检应用")
        verify_generation(p, v, body)
        m, issues = inspect_version(p,v,body["fields"],body.get("sop"),body.get("verification"))
        if issues or rel.fingerprint(m)!=body["digest"]:
            raise ValueError("预检未通过或清单已变化，请重新预检")
        if AppPublication.query.filter_by(revision=vid).first():
            raise ValueError("此版本已发布，请保存新版本后再发布")
        review=review_for(p,vid)
        if review:
            if review.actor==current_user().id:
                raise Forbidden("须由另一位项目负责人或管理员审核发布")
            if review.data["state"]!="pending" or review.data["digest"]!=body["digest"]:
                raise ValueError("请重新提交与清单一致的版本")
            approved=dict(review.data,state="approved",reviewer=current_user().id)
            if ControlRecord.query.filter_by(id=review.id,data=review.data).update(dict(data=approved),synchronize_session=False)!=1:
                raise ValueError("审核记录已变化")
        elif current_app.config.get("EDGE_P6_PREVIEW") and not (resource_hub.platform() or customer_policy.manager()):
            raise Forbidden("客户发布需先送审")
        pub = AppPublication(org=p.org,project=pid,pipeline=v.pipeline_id,revision=vid,version=v.version,
                             manifest=m,digest=body["digest"],author=current_user().id)
        db.session.add(pub)
        db.session.add(Activity(project=pid,author=pub.author,action="发布应用",
                                info=dict(app=pub.pipeline,version=v.version,digest=pub.digest)))
        db.session.commit()
        return resource_hub.ok(pub.id)


# Model identity belongs to the logical product, independently of version,
# endpoint, number of component files and application ID.
_TEXT = ("sam3_text_detect_672_fp16.bmodel", 715370496, "ada33b7b3649455e32618ef7ea5801403844cc19a2ef26e6d033d2f07b14c2cd")
NATIVE = {
    "sam3": ("SAM3 开放词汇检测", "sam3-detect", [
        ("sam3_head_detect_672_fp16.bmodel", 89665536, "76ea0f256e0439d42b4ef07ac4099eea4c0ced514b2d6ba5c7fa86686a965d0d"),
        ("sam3_vision_detect_672_fp16.bmodel", 928776192, "d674ca58afa0bfe3a67431d01212596307d37ca474a4b05606820201b7e6c8d2"), _TEXT]),
    "sam3_seg": ("SAM3 实例分割", "sam3-segment", [
        ("sam3_head_672_fp16.bmodel", 77750272, "1dc29a5f3080339ec15c2601ec8b82f4f7ce38afcb0985bd43320cc263a064dd"),
        ("sam3_vision_672_fp16.bmodel", 940720128, "60c1cd99037666c1e41a9e248a856e77ad19dc3271e5df5e16e5f88d00037156"), _TEXT]),
    "yolov5": ("YOLOv5s 高速检测", "yolov5s", [
        ("yolov5s_v6.1_3output_fp16_1b.bmodel", 14911280, "a06cea0ee830f4b4641b44a218aa24b5dc9ef4406a9ad0be3b818ddde13842c0")]),
    "vlm": ("视觉复核 · Qwen3-VL-4B", "Qwen3-VL-4B-Instruct", []),
}


def native_manifest(engine):
    name, identity, parts = NATIVE[engine]
    fields = defaults()
    fields["Region"].update(Editable=False, Options=["full"])
    return dict(app="p5-native-" + engine.replace("_", "-"), name=name, version=1,
                chip="BM1684X", engine=engine, runtime=caps.NATIVE, fields=fields,
                dependencies=[], models=["native-" + identity],
                components=[dict(name=k, size=n, sha256=h) for k, n, h in parts])


def product_versions():
    from flask import has_app_context
    for key in NATIVE:
        yield native_manifest(key)
    if has_app_context():
        for row in ControlRecord.query.filter_by(org=0, project=0, kind="native-release").order_by(ControlRecord.id):
            yield row.data["manifest"]


def native_catalog():
    for m in product_versions():
        item = dict(ID=m["app"], Name=m["name"], Version=m["version"], Models=m["models"],
                    Chip=m["chip"], Sample=False, Contract=dict(Digest=rel.fingerprint(m),
                                                               Runtime=m["runtime"], **m["fields"]))
        if m["runtime"] == caps.TARGETS:
            item["Targets"] = m["targets"]
        yield item


def native_checked(app):
    if app["ID"].startswith("p5-native-mix-"):
        from . import composition
        return composition.checked(app)
    for m in product_versions():
        if (m["app"] == app["ID"] and m["version"] == app["Version"]
                and rel.fingerprint(m) == app["Contract"]["Digest"]
                and m["runtime"] == app["Contract"].get("Runtime")):
            if m["runtime"] == caps.TARGETS:
                caps.validate_targets(m["engine"], m.get("targets"))
                if (app.get("Models") != m["models"] or app.get("Targets", m["targets"]) != m["targets"]):
                    raise ValueError("目标词或计量模型已变化，请重新预检")
            elif m["runtime"] != caps.NATIVE or "targets" in m:
                raise ValueError("内置应用与目标词协议不一致")
            return m
    raise ValueError("内置应用清单已变更，请重新预检")


def release_native(body, actor):
    """Version approved runtime profiles. Never accept executable paths from a client."""
    import re
    import hashlib
    if not isinstance(body,dict) or body.get("engine") not in tuple(NATIVE):
        raise ValueError("不支持的内置引擎")
    m=native_manifest(body["engine"])
    name=body.get("name")
    confidence=body.get("confidence")
    if (not isinstance(name,str) or not name.strip() or not name.isprintable() or len(name)>48 or
            type(confidence)!=int or not 1<=confidence<=100):
        raise ValueError("请核对名称和默认置信度")
    m["name"]=name.strip()
    m["fields"]["Confidence"]["Default"]=confidence
    if "targets" in body:
        caps.validate_targets(m["engine"], body["targets"])
        m.update(runtime=caps.TARGETS, targets=body["targets"])
    if m["engine"]=="vlm":
        code=body.get("model")
        if not isinstance(code,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,47}",code):
            raise ValueError("外接模型须提供稳定的模型编号")
        if code!=NATIVE["vlm"][1]:
            m["app"]+="-"+hashlib.sha256(code.encode()).hexdigest()[:16]
            m["models"]=["native-vlm-"+code]
    previous=max((v["version"] for v in product_versions() if v["app"]==m["app"]),default=0)
    if type(body.get("previous")) != int or body["previous"] != previous:
        raise ValueError("目录版本已变化，请重新核对")
    m["version"]=previous+1
    db.session.add(ControlRecord(org=0,project=0,actor=actor,kind="native-release",
        subject=m["app"]+"-"+str(m["version"]),data={"manifest":m}))
    db.session.commit()
    return m["version"]
