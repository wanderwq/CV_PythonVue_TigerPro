"""Per-project application offers. A listing can narrow an existing entitlement, never grant one."""
from werkzeug.exceptions import Conflict, Forbidden

from extensions import db
from models.project import ControlRecord, FleetJob
from security import current_user
from services import releases as rel, resource_hub as hub, v5_evaluation as evaluation

OFFER = "v5-market"
REPORT = "v5-score"
SCENES = ("园区与工地", "工厂与仓储")


def scoped(org, pid, kind):
    return ControlRecord.query.filter_by(org=org, project=pid, kind=kind)


def row_for(p, kind, key):
    return scoped(p.org, p.id, kind).filter_by(subject=key).first()


def insert(p, kind, key, data):
    row = ControlRecord(org=p.org, project=p.id, kind=kind, subject=key,
                        actor=current_user().id, data=data)
    db.session.add(row)
    return row


def transition(p, kind, key, row, generation, payload):
    version = row.data["generation"] if row else 0
    if type(generation) is not int or generation != version:
        raise Conflict("记录已变更，请重新加载")
    data = dict(payload, generation=version+1)
    if not row:
        insert(p, kind, key, data)
    elif not ControlRecord.query.filter_by(id=row.id, data=row.data).update(
            dict(data=data, actor=current_user().id), synchronize_session=False):
        raise Conflict("其他人已更新该记录，请刷新后重新操作")
    return data


def digest(app):
    return app.get("Contract", {}).get("Digest")


def key_of(app):
    return rel.fingerprint([app["ID"], app["Version"], digest(app)])


def current_license(app):
    return app.get("Policy", {}).get("Grant")


def authorized(org, pid, apps):
    """Enforced in the shared online, offline and batch order validator."""
    if not apps:
        return apps
    policies = {row.subject: row.data for row in scoped(org, pid, OFFER)}
    result = []
    for app in apps:
        entry = policies.get(key_of(app))
        if not entry or (entry["state"] == "acquired" and entry["grant"] == current_license(app)):
            result.append(app)
    return result


def candidates(p):
    from services.account_preview import source_catalog
    return [app for app in source_catalog(p.org, p.id) if digest(app) and not app.get("Sample")]


def select(p, key):
    app = next((a for a in candidates(p) if key_of(a) == key), None)
    if not app:
        raise Forbidden("此应用版本不可见、许可过期或产物已变更")
    return app


def plan(app):
    from services import fleet, publications
    m = fleet.delivery_manifest(app)
    if (rel.fingerprint(m) != digest(app) or m["chip"] != "BM1684X"
            or sorted(set(app["Models"])) != sorted(set(m["models"]))):
        raise ValueError("产物、芯片或计量模型与清单不一致")
    engine = m.get("engine")
    nodes = [dict(id=node["id"], type=node["type"]) for node in m.get("graph", {}).get("nodes", [])]
    if engine:
        nodes = [dict(id=i, type="native."+i) for i in
                 (["yolov5", "sam3", "vlm"] if engine == "mixed" else [engine])]
    elif not nodes or any(n["type"] not in publications.SUPPORTED for n in nodes):
        raise ValueError("存在无盒端实现的节点，请回到编排检查")
    if not engine:
        from services.v5_execution import diagnose
        issues = diagnose(m["graph"]["nodes"], m["graph"]["edges"], m["dependencies"], m["fields"])
        if issues:
            raise ValueError(issues[0])
    if m.get("review"):
        nodes.append(dict(id="review", type="native.vlm"))
    sizes = {c["sha256"]: c["size"] for c in m.get("components", [])}
    for dep in m["dependencies"]:
        sizes[dep["bmodel"]] = (publications.builds.folder(dep["build"]) / "det.bmodel").stat().st_size
    return dict(digest=digest(app), runtime=m["runtime"], graph=m.get("graphDigest"),
                fields=m["fields"], models=sorted(set(m["models"])), nodes=nodes,
                external=engine in ("vlm", "mixed") or bool(m.get("review")), chip=m["chip"],
                bytes=sum(sizes.values()),
                versions=[{k: d[k] for k in ("model", "version", "digest", "bmodel", "precision")}
                          for d in m["dependencies"]])


def receipt(p, app, value):
    if not isinstance(value, str) or len(value) > 32:
        raise ValueError("请选择真实部署回执")
    job = FleetJob.query.filter_by(id=value, project=p.id, op="deploy", state="done").first()
    item = (job.detail.get("order") or {}).get("App") if job else None
    if not item or key_of(item) != key_of(app):
        raise ValueError("缺少同项目、同清单的成功部署回执")
    return dict(job=job.id, device=job.device, created=job.created)


def summary(row):
    data = row.data
    score = data["result"]
    return dict(id=row.id, key=data["key"], name=data["name"], version=data["version"],
                created=row.created.isoformat()+"Z", actor=row.actor, evidence=data["evidence"],
                algorithm=score["algorithm"], digest=score["digest"], truthDigest=score["truthDigest"],
                metrics=score["metrics"], blocked=score["blocked"],
                origin=data["input"]["origin"], window=data["input"]["window"],
                criteria=data["input"]["criteria"], environment=data["input"]["environment"])


def report_for(p, rid):
    if type(rid) is not int:
        raise ValueError("请先选择评测报告")
    row = scoped(p.org, p.id, REPORT).filter_by(id=rid).first()
    if not row:
        raise Forbidden("无此报告的访问权限")
    return row


def archive(p, body):
    app = select(p, body.get("key"))
    execution = plan(app)
    result = evaluation.score(body.get("input"))
    proof = receipt(p, app, body["job"]) if body.get("job") else None
    record = dict(key=key_of(app), name=app["Name"], version=app["Version"],
                  plan=execution, input=body["input"], result=result, evidence=proof)
    unique = rel.fingerprint(record)
    row = row_for(p, REPORT, unique)
    if not row:
        row = insert(p, REPORT, unique, record)
        hub.record(p.id, "归档业务评测", report=unique, digest=digest(app))
        db.session.commit()
    return summary(row)


def gate(p, app, rid, actor):
    row = report_for(p, rid)
    data = row.data
    if not data["evidence"] or data["key"] != key_of(app) or data["plan"] != plan(app):
        raise ValueError("请提交绑定此版本及真实盒子回执的评测")
    if actor == row.actor:
        raise Forbidden("须由未提交评测的独立平台审核人操作")
    receipt(p, app, data["evidence"]["job"])
    result = evaluation.score(data["input"])
    if result != data["result"] or result["blocked"] or rel.fingerprint(data) != row.subject:
        raise ValueError("未满足上架条件，请核对评测、覆盖范围和来源")
    return row


def change(p, body):
    app = select(p, body.get("key"))
    key = key_of(app)
    existing = row_for(p, OFFER, key)
    previous = existing.data if existing else {}
    state = previous.get("state", "candidate")
    if existing and previous["grant"] != current_license(app):
        state = "retired"
    action = body.get("action")
    actor = current_user().id
    if action == "acquire":
        if state != "listed" or current_license(app) != previous["grant"]:
            raise Conflict("应用尚未上架、已经取得或授权变更")
        plan(app)
        payload = dict(previous, state="acquired", recipient=actor)
    elif action == "retire":
        hub.require_platform()
        if state not in ("listed", "acquired", "pending"):
            raise Conflict("状态已变更，无法下架")
        payload = dict(previous, state="retired", notice=hub.text(body.get("notice"), 160))
    elif action == "submit":
        if hub.platform():
            raise Forbidden("请由客户项目负责人提交，平台管理员独立审核")
        if state not in ("candidate", "retired", "rejected") or body.get("scene") not in SCENES:
            raise Conflict("请选择候选版本与适用场景")
        report = report_for(p, body.get("report"))
        if (report.data["key"] != key or report.data["result"]["blocked"]
                or not report.data["evidence"] or report.actor != actor):
            raise ValueError("需本人归档的同版实测达标报告和成功部署回执")
        if body.get("verified") is not True:
            raise ValueError("请确认已核对许可、人工真值、环境和计量依赖")
        item = {name: hub.text(body.get(name), 180) for name in
                ("rights", "use", "limits", "fallback", "success", "failure")}
        payload = dict(item, scene=body["scene"], grant=current_license(app), state="pending",
                       report=report.id, submitted=actor, execution=plan(app))
    elif action in ("approve", "reject"):
        hub.require_platform()
        if state != "pending" or actor == previous["submitted"]:
            raise Forbidden("仅独立审核人可处理待审版本")
        if action == "approve":
            if previous["grant"] != current_license(app) or previous["execution"] != plan(app):
                raise Conflict("版本或许可已发生变化，请退回重新提交")
            gate(p, app, previous["report"], actor)
        payload = dict(previous, reviewer=actor, review=hub.text(body.get("review"), 180),
                       state="listed" if action == "approve" else "rejected")
    else:
        raise ValueError("未知商城操作")
    data = transition(p, OFFER, key, existing, body.get("generation"), payload)
    hub.record(p.id, "商城版本变更", key=key, app=app["ID"], version=app["Version"],
               actionName=action, state=data["state"], generation=data["generation"],
               report=data.get("report"), note=data.get("notice") or data.get("review"))
    db.session.commit()
    return dict(state=data["state"], generation=data["generation"])


def inventory(p, operator, can_evaluate):
    records = {r.subject: r.data for r in scoped(p.org, p.id, OFFER)}
    items = []
    for app in candidates(p):
        key = key_of(app)
        raw = records.get(key)
        entry = dict(raw or {"state": "candidate", "generation": 0})
        if raw and raw["grant"] != current_license(app):
            entry["state"] = "retired"
            entry["notice"] = "授权已变更，请重新核对"
        if not operator and current_user().id != p.owner and entry["state"] not in ("listed", "acquired", "retired"):
            entry = {"state": "candidate", "generation": 0}
        if entry.get("report"):
            report = report_for(p, entry["report"])
            entry["metrics"] = report.data["result"]["metrics"]
            entry["window"] = report.data["input"]["window"]
        if not operator and current_user().id != p.owner:
            for name in ("rights", "grant", "reviewer", "review", "recipient", "submitted", "report"):
                entry.pop(name, None)
        try:
            execution = plan(app)
            if execution['runtime'].startswith('se7-sop-'):
                from services import fleet
                spec=fleet.delivery_manifest(app)['sop']
                entry['packing']=dict(minimum='7.8.0' if spec['schema']==2 else '7.7.0',
                                      rate=spec['minFps'],parts=[p['name']+' × '+str(p['qty'])+('（选放）' if p['optional'] else '')
                                            for p in spec.get('parts',[])] or ['主件','配件包','说明书（选放）' if spec['optionalManual'] else '说明书'])
            error = ""
        except (ValueError, Forbidden, OSError):
            error, execution = "运行清单或产物无效，须重新检查版本", None
        items.append(dict(key=key, app=app, entry=entry, execution=execution, error=error,
                          source="定向授权" if app.get("Policy") else (
                              "平台提供" if app["ID"].startswith("p5-native-") and not app.get("Mix") else "项目私有")))
    if can_evaluate:
        jobs = {}
        for job in FleetJob.query.filter_by(project=p.id, op="deploy", state="done").order_by(
                FleetJob.created.desc()).limit(500):
            app = job.detail.get("order", {}).get("App")
            if app and digest(app):
                jobs.setdefault(key_of(app), []).append(dict(id=job.id, device=job.device, created=job.created))
        for item in items:
            item["jobs"] = jobs.get(item["key"], [])
    return items
