"""One verified work organization per request. NULL assets stay in platform custody."""
from contextlib import contextmanager
from contextvars import ContextVar

from flask import has_request_context, request
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, with_loader_criteria
from werkzeug.exceptions import Forbidden

from models.ai_model import AiModel
from models.org_asset import OrgAsset
from models.face import FacePerson, FaceEmbedding
from models.camera import Camera, CameraGrouping
from models.pipeline import AiPipeline, AiApplicationInfo, AiPipelineVersion, AiPipelineRun
from models.training import ModelRevision, RevisionDecision

KEY = "platform.verified_work_org"
_worker_org = ContextVar("worker_org", default=None)


def bind(user):
    from services.organization_auth import current_context
    if KEY in request.environ:
        return
    org = current_context(user)
    if org is None and not user.is_admin:
        raise Forbidden("请选择有效的企业或部门身份")
    if org is not None:
        from security import has_perm
        request.environ["platform.catalog_read"] = has_perm(user, "ai:model:list")
    request.environ[KEY] = org


def current():
    if has_request_context():
        return request.environ.get(KEY)
    return _worker_org.get()


@contextmanager
def worker_scope(org):
    token = _worker_org.set(org)
    try:
        yield
    finally:
        _worker_org.reset(token)


@event.listens_for(Session, "do_orm_execute")
def filter_assets(state):
    org = current()
    if org is None or not (state.is_select or state.is_update or state.is_delete):
        return
    # SQL predicates apply before pagination, aggregates and relationship loading.
    # Public visibility applies to reads only. Releases, jobs and version lineage
    # deliberately retain their own narrower organization checks below.
    if state.is_select and has_request_context() and request.environ.get("platform.catalog_read"):
        predicate = lambda model: (model.work_org == org) | model.in_catalog
    else:
        predicate = lambda model: model.work_org == org
    state.statement = state.statement.options(
        with_loader_criteria(OrgAsset, predicate, include_aliases=True, propagate_to_loaders=False))
    for child, fk, parent in (
        (AiApplicationInfo, "pipeline_id", AiPipeline),
        (AiPipelineVersion, "pipeline_id", AiPipeline),
        (AiPipelineRun, "pipeline_id", AiPipeline),
        (FaceEmbedding, "person_id", FacePerson),
        (CameraGrouping, "camera_id", Camera),
        (ModelRevision, "family", AiModel),
        (RevisionDecision, "family", AiModel),
    ):
        ids = parent.__table__.select().with_only_columns(parent.id).where(parent.work_org == org).correlate(None)
        state.statement = state.statement.options(
            with_loader_criteria(child, getattr(child, fk).in_(ids), include_aliases=True,
                                 propagate_to_loaders=False))


@event.listens_for(Session, "before_flush")
def stamp_assets(session, *_):
    org = current()
    if org is None:
        return
    for item in session.new | session.dirty | session.deleted:
        if not isinstance(item, OrgAsset):
            continue
        if isinstance(item, AiModel) and (item.public_base or inspect(item).attrs.public_base.history.has_changes()):
            raise Forbidden("仅平台管理员可管理公共基础模型")
        if item in session.new and item.work_org is None:
            item.work_org = org
        if item.work_org != org or (item not in session.new and inspect(item).attrs.work_org.history.has_changes()):
            raise Forbidden("不可跨工作组织更改资源")


def scoped_target(target):
    """Pass only the validated organization to a thread, never a request or DB session."""
    org = current()

    def run(*args, **kwargs):
        with worker_scope(org):
            return target(*args, **kwargs)
    return run


def output_folder(setting="OUTPUT_FOLDER"):
    """Resolve before scheduling video work so background threads inherit a fixed path."""
    from pathlib import Path
    from flask import current_app
    root = Path(current_app.config[setting])
    org = current()
    if org is not None:
        root = root / "organizations" / str(org)
        if not has_request_context() or request.method not in ("GET", "HEAD"):
            root.mkdir(parents=True, exist_ok=True)
    return str(root)


def visible_video_job(job):
    if not job or job.get("_work_org") != current():
        return None
    return {k: v for k, v in job.items() if k != "_work_org"}
