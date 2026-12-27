"""Delete mutable drafts and label tasks without rewriting released data or audit history."""
from contextlib import nullcontext
from datetime import datetime, timezone
import shutil
import uuid

from flask import current_app
from sqlalchemy import inspect
from werkzeug.exceptions import Conflict, Forbidden

from extensions import db
from models.training import TrainingJob
from security import current_user
from services import asset_access, customer_limits, fleet, resource_hub, v5_events, v5_labels


def owner_project(folder):
    marker = folder/".project"
    if folder.is_symlink() or marker.is_symlink():
        raise Conflict("数据集路径异常，请核对归属")
    if not marker.is_file():
        return None
    value = marker.read_text().strip()
    if not value.isdigit() or not int(value):
        raise Conflict("草稿所属项目无效，请核对归属")
    return int(value)


def unlink_records(ds, pid, *, reused=False):
    # The same integer may be a model version, a release, a project or a different customer's asset.
    # Only active working labels are disposable. Frozen decisions live in the release manifest.
    from models.project import ControlRecord
    tasks = ControlRecord.query.filter_by(org=ds.work_org, project=pid, kind=v5_labels.TASK).filter(
        ControlRecord.subject.startswith(f"{ds.id}-"))
    removed = tasks.delete(synchronize_session=False)
    detached = 0
    at = int(datetime.now(timezone.utc).timestamp())
    if inspect(db.session.connection()).has_table(v5_events.Entry.__tablename__):
        # Retain deduplication keys, revocations and any unresolved cleanup requests.
        history = v5_events.Entry.query.filter_by(org=ds.work_org, project=pid, kind="sample", state="accepted")
        for sample in history.filter(v5_events.Entry.data["dataset"].as_integer() == ds.id).with_for_update():
            data = dict(sample.data)
            if type(data.get("dataset")) is not int or data["dataset"] != ds.id:
                continue
            track = (dict(datasetDetachedAt=at, datasetDetachedBy=current_user().id) if reused else
                     dict(datasetDeletedAt=at, datasetDeletedBy=current_user().id))
            sample.data = dict(data, dataset=None, deletedDatasetId=ds.id, **track)
            detached += 1
    if removed or detached or not reused:
        resource_hub.record(pid, "清理历史草稿关联" if reused else "删除数据集草稿",
                            datasetId=ds.id, org=ds.work_org,
                            clearedLabels=removed, detachedSamples=detached, time=at)


def remove(ds):
    snapshot = v5_labels.identity(ds)
    _, org, _, _ = snapshot
    folder = v5_labels.root(ds)
    raw = folder/"raw"
    pid = owner_project(folder)
    scoped = bool(org and pid and current_app.config.get("EDGE_V4_PREVIEW"))
    hidden = folder.with_name(".deleted-" + uuid.uuid4().hex)
    moved = False
    if scoped:
        from pathlib import Path
        Path(current_app.instance_path).mkdir(parents=True, exist_ok=True)
    # Same ordering as sample review: event journal, organization storage, then draft.
    with (fleet.serial() if scoped else nullcontext()), customer_limits.storage_lock(org):
        with (v5_labels.lock(raw) if raw.exists() else nullcontext()):
            db.session.rollback()
            ds = v5_labels.fresh(snapshot)
            asset_access.confirm_delete(ds)
            if owner_project(folder) != pid:
                raise Conflict("草稿所属项目已变更，请刷新")
            if pid:
                from routes.projects import project_for
                if project_for(pid).org != org:
                    raise Forbidden("数据集归属与项目不一致")
            if TrainingJob.query.filter_by(dataset_id=ds.id).first():
                raise ValueError("该数据集已被训练任务引用，无法删除")
            try:
                if scoped:
                    unlink_records(ds, pid)
                db.session.delete(ds)
                db.session.flush()
                if folder.exists():
                    # Same filesystem rename, before commit. Never recursively remove the numeric
                    # directory after commit, since SQLite may have already reused the old ID.
                    folder.rename(hidden)
                    moved = True
                db.session.commit()
            except BaseException:
                db.session.rollback()
                if moved:
                    hidden.rename(folder)
                raise
    if moved:
        try:
            shutil.rmtree(hidden)
        except OSError:
            current_app.logger.exception("数据集已逻辑删除，隔离目录待清理 %s", hidden.name)
            return False
    return True
