"""First visit to a customer's cloud workspace, using server-authorized scope."""
from flask import current_app, jsonify
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import Activity, BuildRun, ControlRecord, FleetJob, Project
from security import current_user, has_perm, permission_required
from services import account_preview as accounts
from services.asset_access import actor, bridge_owner
from services.edge_preview import Conflict
from services.organization_auth import current_context


def ensure_default(org, user):
    """The marker and the project must commit together, including on first-login races."""
    if Project.query.filter_by(org=org).first():
        return
    marker = dict(org=org, project=0, kind="workspace", subject="default-project")
    try:
        record = ControlRecord(**marker, actor=user.id, data={})
        db.session.add(record)
        db.session.flush()  # Unique constraint on (org, project, kind, subject).
        p = Project(owner_ref=actor(), org=org, owner=user.id, name="默认项目")
        db.session.add(p)
        db.session.flush()
        record.data = {"project": p.id}
        db.session.add(Activity(project=p.id, author=user.id, action="首次使用创建默认项目"))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        # Read a fresh snapshot after the competing transaction completes.
        record = ControlRecord.query.filter_by(**marker).first()
        if not record or not Project.query.filter_by(org=org, id=record.data.get("project")).first():
            raise


def visible_projects(org, project_for):
    rows = []
    for p in Project.query.filter_by(org=org).order_by(Project.id):
        try:
            project_for(p.id)
        except Forbidden:
            continue
        rows.append(dict(id=p.id, name=p.name, manage=p.owner == current_user().id,
                         orders=0, builds=0, running=0, failed=0))
    by_id = {p["id"]: p for p in rows}
    if rows and current_app.config.get("EDGE_P6_PREVIEW"):
        jobs = db.session.query(FleetJob.project, db.func.count()).filter(
            FleetJob.project.in_(by_id.keys()),
            FleetJob.state.in_(["offline", "preparing", "queued", "sent"]))
        for pid, count in jobs.group_by(FleetJob.project):
            by_id[pid]["orders"] = count
    if rows and current_app.config.get("EDGE_P4_PREVIEW") and has_perm(current_user(), "ai:training:list"):
        runs = db.session.query(BuildRun.project, BuildRun.state, db.func.count()).filter(
            BuildRun.org == org, BuildRun.project.in_(by_id.keys()))
        for pid, state, total in runs.group_by(BuildRun.project, BuildRun.state):
            by_id[pid]["builds"] += total
            if state in {"failed", "compile_failed"}:
                by_id[pid]["failed"] += total
            elif state in {"queued", "training", "evaluating", "compiling"}:
                by_id[pid]["running"] += total
    return rows


def attach_workspace(bp, project_for):
    @bp.post("/accounts/<int:customer>/workspace")
    @permission_required("ai:edge:list")
    def workspace(customer):
        user = current_user()
        if (not current_app.config.get("EDGE_V4_PREVIEW") or user.is_admin or bridge_owner()
                or current_context(user) != customer):
            raise Forbidden("请使用客户账号进入本组织工作区")
        scope = accounts.account_info(customer, 0, project_for)
        try:
            state = accounts.customer_state(scope)
        except (Conflict, OSError):
            return jsonify(code=503, message="套餐状态暂时不可用，请重试"), 503
        valid = state["Until"] > state["Now"]
        # A delivery-only customer may initialize the first workspace without
        # obtaining training, arbitrary project creation, or membership grants.
        if valid and current_app.config.get("EDGE_PREVIEW_WRITES") and (
                has_perm(user, "ai:edge:deliver") or
                (has_perm(user, "ai:training:list") and has_perm(user, "ai:training:add"))):
            ensure_default(customer, user)

        # Do not reveal names, activity, or counts of inaccessible projects.
        active = visible_projects(customer, project_for) if state["Until"] else []
        unavailable = None
        if valid and not active:
            unavailable = ("no-access" if Project.query.filter_by(org=customer).first()
                           else "no-project")
        return jsonify(code=0, data=dict(active=valid, until=state["Until"], projects=active,
                                         unavailable=unavailable))
