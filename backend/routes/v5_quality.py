"""Market and quality workspaces. All lookups are re-scoped on every request."""
from flask import Blueprint, current_app, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Conflict, Forbidden

from extensions import db
from models.pipeline import AiPipelineVersion
from models.project import AppPublication, ControlRecord, Project
from routes.projects import project_for
from security import current_user, has_perm, login_required, permission_required
from services import account_preview, publications, resource_hub as hub
from services import v5_evaluation as evaluation, v5_labels as labels, v5_market as market

v5_quality_bp = Blueprint("v5_quality", __name__, url_prefix="/api/ai/v5/quality")
bp = v5_quality_bp


@bp.errorhandler(Conflict)
@bp.errorhandler(IntegrityError)
@bp.errorhandler(ValueError)
@bp.errorhandler(OSError)
@bp.errorhandler(Forbidden)
def invalid(exc):
    db.session.rollback()
    if isinstance(exc, (Conflict, Forbidden)):
        status, message = exc.code, exc.description
    elif isinstance(exc, IntegrityError):
        status, message = 409, "记录已更新，请重新加载再操作"
    else:
        status, message = 400, str(exc) if isinstance(exc, ValueError) else "文件暂不可用，请核实版本"
    return jsonify(code=status, message=message), status


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


def payload(limit=1024*1024):
    if request.content_length is not None and request.content_length > limit:
        raise ValueError("提交内容过大，请拆分批次")
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError("请提供有效数据")
    return value


def permits():
    user = current_user()
    return dict(platform=hub.platform(), actor=user.id, market=has_perm(user, "ai:edge:deliver"),
                compat=has_perm(user, "ai:pipeline:query"),
                evaluation=has_perm(user, "ai:edge:deliver") and has_perm(user, "ai:pipeline:query"),
                annotations=has_perm(user, "ai:training:query"),
                edit=has_perm(user, "ai:training:edit"))


def scope(pid, write=False, owner=False):
    hub.enabled(write)
    p = project_for(pid, owner)
    if not p.org or not current_app.config.get("EDGE_P5_PREVIEW"):
        raise Forbidden("请先进入已启用的客户项目")
    account_preview.account_info(p.org, p.id, project_for)
    return p


@bp.get("/projects")
@login_required
def projects():
    hub.enabled()
    roles = permits()
    if not any(roles[k] for k in ("market", "annotations", "compat")):
        raise Forbidden("缺少应用、标注或编排权限")
    items = []
    for p in Project.query.filter(Project.org.isnot(None)).order_by(Project.id):
        try:
            scope(p.id)
        except Forbidden:
            continue
        items.append(dict(id=p.id, org=p.org, name=p.name,
                          manage=current_user().is_admin or p.owner == current_user().id))
    return hub.ok(dict(roles=roles, projects=items))


@bp.get("/<int:pid>/market")
@permission_required("ai:edge:deliver")
def market_index(pid):
    p = scope(pid)
    roles = permits()
    return hub.ok(market.inventory(p, roles["platform"], roles["evaluation"]))


@bp.post("/<int:pid>/market")
@permission_required("ai:edge:deliver")
def update_listing(pid):
    body = payload(8192)
    if body.get("action") == "submit":
        require_evaluation()
    return hub.ok(market.change(scope(pid, True, True), body))


def require_evaluation():
    if not permits()["evaluation"]:
        raise Forbidden("业务评测需本项目的应用与下发权限")


@bp.get("/<int:pid>/reports")
@permission_required("ai:pipeline:query")
def history(pid):
    require_evaluation()
    p = scope(pid)
    reports = market.scoped(p.org, p.id, market.REPORT).order_by(ControlRecord.id.desc()).limit(100)
    return hub.ok([market.summary(row) for row in reports])


@bp.get("/<int:pid>/reports/<int:rid>")
@permission_required("ai:pipeline:query")
def replay(pid, rid):
    require_evaluation()
    row = market.report_for(scope(pid), rid)
    evaluation.check(market.rel.fingerprint(row.data) == row.subject, "归档摘要不一致，请暂停使用")
    return hub.ok(dict(row.data, id=rid, reproduced=evaluation.score(row.data["input"]) == row.data["result"]))


@bp.post("/<int:pid>/reports")
@permission_required("ai:pipeline:query")
def evaluate(pid):
    require_evaluation()
    body = payload()
    if body.get("preview") is True:
        scope(pid)
        return hub.ok(evaluation.score(body.get("input")))
    p = scope(pid, True, True)
    return hub.ok(market.archive(p, body))


@bp.get("/<int:pid>/compat/<int:vid>")
@permission_required("ai:pipeline:query")
def inspect(pid, vid):
    p = scope(pid)
    v = db.session.get(AiPipelineVersion, vid)
    if not v or not v.pipeline or v.pipeline.work_org != p.org or v.dag().get("projectId") != p.id:
        raise Forbidden("无此应用版本权限")
    pub = AppPublication.query.filter_by(org=p.org, project=pid, revision=vid).first()
    draft = publications._draft(p.org, p.id, vid)
    review = market.row_for(p, "app-review", str(vid))
    fields = publications._fields(v, pub, review, draft)
    manifest, problems = publications.inspect_version(p, v, fields, publications._sop(pub, review, draft))
    if pub and manifest and market.rel.fingerprint(manifest) != pub.digest:
        problems.append("执行清单与已发布版本不一致，请重新核对")
    graph = v.dag()
    steps = []
    for n in graph.get("nodes", []):
        if not isinstance(n, dict):
            continue
        identity, kind = str(n.get("id")), str(n.get("type"))
        steps.append(dict(id=identity, type=kind, supported=kind in publications.SUPPORTED,
                          problems=[issue for issue in problems if issue.startswith(identity + " · ")]))
    return hub.ok(dict(chip="BM1684X", nodes=steps, fields=fields, problems=problems,
                       actions=publications.preflight_actions(p, v, problems),
                       digest=market.rel.fingerprint(manifest) if manifest and not problems else None,
                       execution=manifest if not problems else None, published=bool(pub)))


@bp.get("/<int:pid>/assets")
@permission_required("ai:training:query")
def assets(pid):
    return hub.ok(labels.project_assets(scope(pid)))


@bp.get("/<int:pid>/datasets/<int:did>")
@permission_required("ai:training:query")
def scan(pid, did):
    p = scope(pid)
    ds = labels.get(p, did)
    if "stem" in request.args:
        return hub.ok(labels.view(p, ds, request.args["stem"]))
    return hub.ok(labels.scan(p, ds))


@bp.post("/<int:pid>/datasets/<int:did>")
@permission_required("ai:training:edit")
def annotate(pid, did):
    if not has_perm(current_user(), "ai:training:query"):
        raise Forbidden("请申请数据集查看权限")
    p = scope(pid, True)
    return hub.ok(labels.update(p, labels.get(p, did), payload(192*1024)))
