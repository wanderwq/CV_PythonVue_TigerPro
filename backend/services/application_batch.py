"""Single-host, serial and cancellable evaluation of saved application versions."""
import json
import os
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone

from flask import current_app, request
from werkzeug.exceptions import Forbidden, NotFound

from extensions import db
from models import User
from models.pipeline import AiPipeline
from models.project import Release
from models.training import TrainingJob
from security import has_perm
from services import releases as rel
from services.batch_detection import evaluate, plan, summary
from services.validation_set import ValidationSet


def now():
    return datetime.now(timezone.utc).isoformat()


def root():
    return rel.storage().parent / ".ai-batches"


def save(path, obj):
    temp = path.with_suffix(".part")
    temp.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    temp.replace(path)


def acquire():
    base = root()
    base.mkdir(exist_ok=True, mode=0o700)
    lock = (base / "worker.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise ValueError("已有批量测试在运行，请稍后再试") from None
    return lock


def scope(pid, app_id, user):
    if not all(has_perm(user, p) for p in ("ai:pipeline:edit", "ai:pipeline:query", "ai:training:query")):
        raise Forbidden("需要应用测试、查询和训练查询权限")
    app = db.session.get(AiPipeline, app_id)
    if not app:
        raise NotFound()
    versions = {v.id: v for v in app.versions if v.dag().get("projectId") == pid}
    if not any(v.version == app.current_version for v in versions.values()):
        raise Forbidden("应用不属于此项目")
    return versions


def home(pid, app_id, user):
    return root() / f"{pid}-{app_id}-{user.id}"


def check_data(pid, aid):
    asset = rel.require(pid, aid, "download", "data")
    if asset.project != pid:
        raise Forbidden("只能使用本项目验证集")
    return asset


def load(folder):
    file = folder / "status.json"
    if not file.is_file():
        raise NotFound()
    job = json.loads(file.read_text())
    if job["state"] == "running":
        # Worker exits release the OS lock even on a crash.
        try:
            with acquire():
                job = json.loads(file.read_text())
                if job["state"] == "running":
                    job.update(state="failed", error="服务中断，未完成的结果不参与统计")
        except ValueError:
            pass
    return job


def options(pid, app_id, user, versions):
    datasets = [
        dict(id=a.id, name=f"{a.family} v{a.version}", count=a.info["counts"]["val"])
        for a in Release.query.filter_by(project=pid, kind="data").order_by(Release.id.desc())
        if a.info.get("counts", {}).get("val")
    ]
    choices = []
    for v in sorted(versions.values(), key=lambda a: -a.version):
        nodes = v.dag().get("nodes", [])
        outputs = [n["id"] for n in nodes if n["type"] == "output.image"]
        linked = set()
        for n in nodes:
            aid = n.get("config", {}).get("releaseId")
            model = db.session.get(Release, aid) if aid else None
            if model and model.project == pid:
                linked.add(model.info.get("snapshotId"))
        choices.append(dict(id=v.id, version=v.version, outputs=outputs,
                            dataId=next((a["id"] for a in datasets if a["id"] in linked), None)))
    jobs = [load(f.parent) for f in home(pid, app_id, user).glob("*/status.json")]
    return dict(versions=choices, datasets=datasets, jobs=sorted(jobs, key=lambda j: j["started"], reverse=True))


def prepare(pid, versions, config):
    if not isinstance(config, dict) or type(config.get("dataId")) is not int:
        raise ValueError("请选择固定验证集")
    asset = check_data(pid, config["dataId"])
    data = ValidationSet(asset)
    if not data.keys or len(data.keys) != asset.info.get("counts", {}).get("val"):
        raise ValueError("验证集为空或数量不一致")
    selected = config.get("versions")
    if not isinstance(selected, list) or not 1 <= len(selected) <= 2:
        raise ValueError("请选择一个或两个版本")
    plans = []
    for item in selected:
        if not isinstance(item, dict) or type(item.get("id")) is not int or item["id"] not in versions:
            raise ValueError("请选择本应用的已保存版本")
        if not isinstance(item.get("output"), str) or any(s["versionId"] == item["id"] for s, _ in plans):
            raise ValueError("请选择不同版本及对应的输出节点")
        plans.append(plan(pid, versions[item["id"]], item["output"], data.classes))
    return asset, data, plans


def idle():
    if TrainingJob.query.filter(~TrainingJob.status.in_(["done", "failed", "cancelled", "canceled", "stopped"])).first():
        raise ValueError("检测到训练或排队任务，请待其结束后再测试")


def start(pid, app_id, user, versions, config):
    asset, data, plans = prepare(pid, versions, config)
    idle()
    lock = acquire()
    try:
        job = dict(id=str(uuid.uuid4()), state="running", started=now(), project=pid, application=app_id,
                   backend=(os.getenv("YOLO_INFER_BACKEND") or "auto").strip().lower(),
                   owner=user.id, dataId=asset.id, dataset=f"{asset.family} v{asset.version}",
                   digest=asset.digest, classes=data.classes, iou=.5, split="val", count=len(data.keys),
                   versions=[s for s, _ in plans], done=0, total=len(data.keys)*len(plans))
        folder = home(pid, app_id, user) / job["id"]
        folder.mkdir(parents=True)
        save(folder / "status.json", job)
        app = current_app._get_current_object()
        org = request.headers.get("X-Org-Id")
        thread = threading.Thread(target=worker, args=(app, org, folder, job.copy(), lock),
                                  daemon=True, name="application-validation")
        thread.start()
        return job
    except Exception:
        lock.close()
        raise


class Cancelled(Exception):
    pass


def worker(app, org, folder, job, lock):
    pid, app_id = job["project"], job["application"]
    status = folder / "status.json"

    def verify():
        from flask import g
        from routes.projects import project_for

        db.session.remove()
        user = db.session.get(User, job["owner"])
        if not user or user.status != "0" or user.del_flag != "0":
            raise Forbidden()
        g.current_user = user
        g.pop(f"org_context_{user.id}", None)
        project_for(pid)
        versions = scope(pid, app_id, user)
        idle()
        return versions

    def progress(i):
        if (folder / "stop").exists():
            raise Cancelled()
        job["position"] = i
        if i % 32 == 0:
            verify()
            check_data(pid, job["dataId"])
            for spec in job["versions"]:
                for model in spec["models"].values():
                    rel.require(pid, model["id"], kind="model")
            db.session.remove()
        if i % 4 == 1:
            save(status, job)

    with lock, app.test_request_context(headers={"X-Org-Id": org} if org else {}):
        try:
            config = dict(dataId=job["dataId"], versions=[
                dict(id=s["versionId"], output=s["output"]) for s in job["versions"]])
            asset, data, plans = prepare(pid, verify(), config)
            if asset.digest != job["digest"] or job["versions"] != [s for s, _ in plans]:
                raise ValueError("数据或应用版本已变化，请重新测试")
            index = [dict(position=i+1) for i in range(len(data.keys))]
            results = []
            for spec, norm in plans:
                job["version"] = spec["version"]
                job["position"] = 1
                save(status, job)
                key = str(spec["versionId"])
                with closing(evaluate(pid, data, spec, norm, progress)) as rows:
                    for row in rows:
                        entry = index[row["position"] - 1]
                        entry[key] = {k: row[k] for k in ("tp", "fp", "fn", "missed")}
                        save(folder / f"{key}-{row['position']}.json", row)
                results.append(summary([entry[key] for entry in index]))
                job["done"] += len(index)
            if (folder / "stop").exists():
                raise Cancelled()
            save(folder / "index.json", index)
            job.update(state="done", results=results)
        except Cancelled:
            job.update(state="cancelled")
        except Forbidden:
            job.update(state="failed", error="项目或资源权限已失效")
        except Exception as exc:
            app.logger.exception("Application batch %s failed", job["id"])
            job.update(state="failed", error=str(exc)[:160] if isinstance(exc, ValueError)
                       else "检测失败，请核对模型、数据和服务日志")
        finally:
            job.update(ended=now())
            save(status, job)


def detail(pid, app_id, user, key, position=None, stop=False):
    folder = home(pid, app_id, user) / str(key)
    job = load(folder)
    if stop and job["state"] == "running":
        (folder / "stop").touch()
    if job["state"] != "done":
        return job
    asset = check_data(pid, job["dataId"])
    if asset.digest != job["digest"]:
        raise ValueError("验证集指纹不符")
    if position is None:
        index = json.loads((folder / "index.json").read_text())
        # Early reports stored unmatched target IDs in the per-image details only.
        for entry in index:
            for spec in job["versions"]:
                vid = str(spec["versionId"])
                if "missed" not in entry[vid]:
                    row = folder / f"{vid}-{entry['position']}.json"
                    entry[vid]["missed"] = json.loads(row.read_text())["missed"]
        return dict(job, rows=index)
    if not 1 <= position <= job["count"]:
        raise ValueError("验证图序号超出范围")
    return [json.loads((folder / f"{s['versionId']}-{position}.json").read_text()) for s in job["versions"]]
