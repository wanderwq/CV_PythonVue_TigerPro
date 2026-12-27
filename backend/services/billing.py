"""Read-only, project-scoped explanations of the account ledger.

The service never computes the balance. The ledger's Used and Reserved are
authoritative, including projects the current user is not allowed to inspect.
"""

from flask import current_app
from werkzeug.exceptions import Forbidden

from models.project import Project, FleetJob
from security import current_user, has_perm
from services.edge_preview import Conflict


def visible_projects(org, project_for):
    names = {}
    for row in Project.query.filter_by(org=org).order_by(Project.id):
        try:
            project_for(row.id)
        except Forbidden:
            continue
        names[row.id] = row.name
    return names


def model_refs(state):
    """Use account-wide installed counts, disclosing only models in this project."""
    refs = state.get("Refs") or {}
    return {model: refs[model] for box in state.get("Boxes", []) for app in (box.get("Apps") or {}).values()
            for model in app["Models"] if model in refs}


def occupancy(scope, project_for, fetch, revision):
    projects = visible_projects(scope["Org"], project_for)
    devices, orders, models = [], [], {}
    installed = {}
    refs = {}
    for pid, name in projects.items():
        current = fetch(dict(scope, Project=pid, Action="state"))
        if current["Revision"] != revision:
            raise Conflict("账户用量正在更新，请刷新后重新查看")
        refs = current["Refs"]
        for box in current["Boxes"]:
            if box["Project"] != pid:
                continue
            device = dict(id=box["ID"], name=box["Name"], group=box["Group"], project=pid, projectName=name)
            applications = []
            for app in (box.get("Apps") or {}).values():
                row = dict(id=app["ID"], name=app["Name"], version=app["Version"], streams=app["Streams"],
                           models=app["Models"])
                applications.append(row)
                for model in app["Models"]:
                    info = models.setdefault(model, dict(name=model, total=refs.get(model), uses=[]))
                    info["uses"].append(dict(device=device["name"], deviceId=device["id"],
                                             project=pid, projectName=name, app=row["name"], version=row["version"]))
            installed[(pid, box["ID"])] = box
            devices.append(dict(device, apps=applications))

    if projects and current_app.config.get("EDGE_P6_PREVIEW"):
        # Hardware transfers are absent from the simulator's Pending array.
        # Only these operation types can reserve a positive quantity. A preparing
        # request can exist before the ledger receives it, so its amounts are unknown.
        jobs = FleetJob.query.filter(FleetJob.project.in_(projects.keys()),
                                    FleetJob.state.in_(["preparing", "queued", "offline", "sent"]),
                                    FleetJob.op.in_(["bind", "deploy", "rollback", "uninstall", "unbind"]))
        for job in jobs.order_by(FleetJob.created, FleetJob.id):
            order = job.detail.get("order") or {}
            if order.get("Org") != scope["Org"] or order.get("Project") != job.project:
                continue
            old = installed.get((job.project, job.device), {})
            app = order.get("App") or {}
            before = (old.get("Apps") or {}).get(app.get("ID"), {})
            deploy = order.get("Action") == "deploy"
            ready = job.state != "preparing"
            streams = app.get("Streams", 0) - before.get("Streams", 0) if deploy else 0
            reserved = sorted(set(app.get("Models", [])) - refs.keys()) if deploy else []
            orders.append(dict(id=job.id, project=job.project, projectName=projects[job.project],
                               device=job.device, deviceName=old.get("Name") or order.get("Name"),
                               op=job.op, state=job.state, due=job.due, created=job.created,
                               app=app.get("Name"), version=app.get("Version"),
                               devices=int(job.op == "bind") if ready else None,
                               streams=streams if ready else None, models=reserved if ready else None))
    # A device can change during a multi-project read. Refuse to join mixed snapshots.
    ending = fetch(dict(scope, Action="state"))
    if ending["Revision"] != revision:
        raise Conflict("账户用量已变化，请刷新后重试")
    return dict(devices=devices, orders=orders, models=sorted(models.values(), key=lambda v:v["name"]),
                revision=revision)


class UsageView:
    """Attach labels only after checking both project membership and asset access."""

    def __init__(self, projects):
        user = current_user()
        self.projects = projects
        self.owner = "user:" + str(user.id)
        self.admin = user.is_admin
        self.training = self.admin or has_perm(user, "ai:training:list")
        self.models = self.admin or has_perm(user, "ai:model:list")
        self.resources = self.admin or has_perm(user, "ai:resource:list")
        self.tasks = {}
        self.outputs = []
        self.storage = []

    def label(self, name, pid=None, owner=None):
        if pid is None:
            if self.admin or owner == self.owner:
                return dict(name=name, project="独立资源")
        elif pid in self.projects:
            return dict(name=name, project=self.projects[pid])

    def dataset(self, row, root):
        if not self.training or root.is_symlink() or root.resolve() != root:
            return
        marker = root / ".project"
        if marker.is_symlink():
            return
        try:
            pid = int(marker.read_text()) if marker.is_file() else None
        except (ValueError, OSError):
            return
        return self.label(row.name, pid, row.owner_ref)

    def task(self, job, build=False):
        if not self.training:
            return
        if build:
            label = self.label(f"训练构建 #{job.id}", job.project)
            dataset = job.plan.get("data")
            data = (dataset.get("name") if isinstance(dataset, dict) else None) or "模型构建"
            complete, key = bool(job.evidence.get("best")), -job.id
            device = job.plan.get("device", "cpu")
        else:
            params = job.hyperparams_dict()
            if not isinstance(params, dict) or type(params.get("projectId")) not in (int, type(None)):
                return
            label = self.label(job.job_name, params.get("projectId"), job.owner_ref)
            data, complete, key = "历史训练任务", job.status == "done", job.id
            device = params.get("device", "—")
        if label:
            self.tasks[key] = label
            if complete:
                date = job.created if build else job.create_time
                self.outputs.append(dict(id=job.id, **label, dataset=data, device=device,
                                         epochs=job.epoch if build else None, created=date.isoformat() if date else ""))
        return label

    def details(self, attempts):
        records = []
        for row in attempts:
            label = self.tasks.get(row.job)
            if not label and not self.admin:
                continue
            records.append(dict(Job=f"构建 #{-row.job}" if row.job < 0 else f"训练 #{row.job}",
                                Project=label["project"] if label else "历史任务", Cards=row.cards,
                                Seconds=row.milliseconds / 1000, Closed=row.closed, Start=row.started.isoformat() + "Z"))
            if len(records) >= 100:
                break
        return dict(UsageRecords=records,
                    TrainingDetails=sorted(self.outputs, key=lambda row:row["created"], reverse=True)[:100],
                    StorageDetails=sorted(self.storage, key=lambda row:row["bytes"], reverse=True)[:100])
