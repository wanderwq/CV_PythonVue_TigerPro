"""Project-scoped, reviewed native compositions and release-specific demonstrations."""
import base64
import io
import secrets

from flask import current_app, request
from werkzeug.exceptions import Forbidden, Conflict

from extensions import db
from models.project import Activity, ControlRecord
from services import app_capabilities, customer_policy
from security import current_user, has_perm, permission_required
from services import publications, resource_hub as hub, releases as rel

KIND = "mixed-release"
DEMO = "app-example"
ENGINES = ("yolov5", "sam3", "vlm")


def pin(m):
    return dict(app=m["app"], version=m["version"], digest=rel.fingerprint(m))


def compose(body, app):
    if not isinstance(body, dict) or set(body) != {"name", "question", "components"}:
        raise ValueError("请选择组成版本并填写复核条件")
    pins = body["components"]
    if not isinstance(pins, list) or len(pins) != len(ENGINES):
        raise ValueError("请选择 YOLO、SAM3 与 VLM 各一个版本")
    versions = list(publications.product_versions())
    parts = []
    for engine, ref in zip(ENGINES, pins):
        selected = next((m for m in versions if m["engine"] == engine and pin(m) == ref), None)
        if not selected or type(ref["version"]) is not int:
            raise ValueError("组成应用版本已变更，请重新选择")
        if selected["runtime"] != app_capabilities.NATIVE or "targets" in selected:
            raise ValueError("当前组合不能继承目标词限制，请选择不限定目标词的版本")
        parts.append(selected)
    models = [m["models"][0] for m in parts]
    model = (models[2].removeprefix("native-vlm-") if parts[2]["app"] != "p5-native-vlm"
             else publications.NATIVE["vlm"][1])
    return dict(app=app, name=hub.text(body["name"], 48), version=1, chip="BM1684X",
                engine="mixed", runtime=app_capabilities.NATIVE, fields=parts[0]["fields"],
                dependencies=[], models=models, components=[c for m in parts for c in m["components"]],
                mix=dict(vlm=model, question=hub.text(body["question"], 240), components=pins))


def item(m):
    return dict(ID=m["app"], Name=m["name"], Version=m["version"], Models=m["models"],
                Chip=m["chip"], Sample=False, Contract=dict(Digest=rel.fingerprint(m),
                                                          Runtime=m["runtime"], **m["fields"]))


def granted(manifest, allowed):
    return all((pin["app"], pin["version"], pin["digest"]) in allowed
               for pin in manifest["mix"]["components"])


def catalog(org, pid):
    allowed = app_capabilities.authorized_versions(org, pid)
    for row in ControlRecord.query.filter_by(org=org, project=pid, kind=KIND).order_by(ControlRecord.id.desc()):
        if row.data["state"] == "approved" and granted(row.data["manifest"], allowed):
            yield dict(item(row.data["manifest"]), Mix=row.data["manifest"]["mix"])


def checked(app):
    row = ControlRecord.query.filter_by(kind=KIND, subject=app["ID"]).one_or_none()
    if row and row.data["state"] == "approved":
        m = row.data["manifest"]
        if (granted(m, app_capabilities.authorized_versions(row.org, row.project))
                and all(app.get(k) == v for k, v in item(m).items() if k != "Sample")):
            return m
    raise ValueError("混合应用未审核或版本已变更，请重新选择")


def image_data(file):
    from PIL import Image, ImageOps
    limit = 2 * 1024 * 1024
    raw = file.read(limit + 1) if file else b""
    if len(raw) > limit:
        raise ValueError("示例图请控制在 2 MB 以内")
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG"]) as image:
            if image.width * image.height > 8_000_000 or getattr(image, "is_animated", False):
                raise ValueError("请选择不超过 800 万像素的静态图片")
            image.thumbnail((960, 640))
            out = io.BytesIO()
            ImageOps.exif_transpose(image).convert("RGB").save(out, "JPEG", quality=82)
            return base64.b64encode(out.getvalue()).decode()
    except (Image.DecompressionBombError, OSError, SyntaxError, TypeError):
        raise ValueError("请提供有效的 JPG 或 PNG 示例图") from None


def attach(bp, project_for):
    def scope(pid, write=False, manage=False):
        from services.account_preview import account_info
        hub.enabled(write)
        p = project_for(pid, manage)
        if (not current_app.config.get("EDGE_P5_PREVIEW") or not current_app.config.get("EDGE_P6_PREVIEW")
                or not p.org or not has_perm(current_user(), "ai:edge:deliver")):
            raise Forbidden("请切换至可下发应用的项目")
        account_info(p.org, pid, project_for, manage)
        return p

    @bp.get("/<int:pid>/compositions")
    @permission_required("ai:pipeline:query")
    def compositions(pid):
        p = scope(pid)
        user = current_user()
        can_edit = has_perm(user, "ai:pipeline:edit") and (user.is_admin or user.id == p.owner or bool(customer_policy.profile(user)))
        rows = ControlRecord.query.filter_by(org=p.org, project=p.id, kind=KIND).order_by(ControlRecord.id.desc())
        return hub.ok(dict(edit=can_edit, direct=customer_policy.manager(), rows=[
            dict(id=r.subject, state=r.data["state"], name=r.data["manifest"]["name"],
                 review=can_edit and (not customer_policy.profile() or customer_policy.manager()) and r.actor != user.id and r.data["state"] == "pending",
                 digest=rel.fingerprint(r.data["manifest"]), **r.data["manifest"]["mix"]) for r in rows]))

    @bp.post("/<int:pid>/compositions")
    @permission_required("ai:pipeline:edit")
    def submit_composition(pid):
        p = scope(pid, True, True)
        if not has_perm(current_user(), "ai:pipeline:query"):
            raise Forbidden("缺少查看应用权限")
        app = "p5-native-mix-" + secrets.token_hex(8)
        m = compose(request.get_json(silent=True), app)
        if not granted(m, app_capabilities.authorized_versions(p.org, p.id)):
            raise Forbidden("组成应用未授权，请重新选择可用版本")
        db.session.add(ControlRecord(org=p.org, project=p.id, actor=current_user().id, kind=KIND,
                                     subject=app, data=dict(manifest=m, state="approved" if customer_policy.manager() else "pending")))
        db.session.add(Activity(project=p.id,author=current_user().id,action="直接发布混合应用" if customer_policy.manager() else "提交混合应用",
                                info=dict(app=app,digest=rel.fingerprint(m))))
        db.session.commit()
        return hub.ok(app)

    @bp.post("/<int:pid>/compositions/<string:app>/review")
    @permission_required("ai:pipeline:edit")
    def review_composition(pid, app):
        p = scope(pid, True, True)
        if customer_policy.profile() and not customer_policy.manager():
            raise Forbidden("请由企业管理员确认或退回")
        r = ControlRecord.query.filter_by(org=p.org, project=p.id, kind=KIND, subject=app).first()
        if not r or r.actor == current_user().id or not has_perm(current_user(), "ai:pipeline:query"):
            raise Forbidden("须由另一位项目负责人或管理员审核")
        body = request.get_json(silent=True)
        m = r.data["manifest"]
        if (r.data["state"] != "pending" or not isinstance(body, dict)
                or body.get("digest") != rel.fingerprint(m) or type(body.get("approve")) is not bool):
            raise Conflict("请重新获取待审版本")
        if body["approve"]:
            rebuilt = compose(dict(name=m["name"], question=m["mix"]["question"],
                                   components=m["mix"]["components"]), app)
            if rebuilt != m or not granted(m, app_capabilities.authorized_versions(p.org, p.id)):
                raise Conflict("组成应用有变动，请重新提交")
        state = "approved" if body["approve"] else "rejected"
        data = dict(r.data, state=state, reviewer=current_user().id)
        if ControlRecord.query.filter_by(id=r.id, data=r.data).update(dict(data=data), synchronize_session=False) != 1:
            raise Conflict("审核状态已变更")
        db.session.add(Activity(project=p.id, author=current_user().id, action="审核混合应用",
                                info=dict(app=app, digest=body["digest"], state=state)))
        db.session.commit()
        return hub.ok(state)

    @bp.route("/<int:pid>/app-example/<string:app>/<int:version>", methods=["GET", "PUT", "DELETE"])
    @permission_required("ai:edge:deliver")
    def example(pid, app, version):
        from services.account_preview import source_catalog as available
        write = request.method in ("PUT", "DELETE")
        p = scope(pid, write)
        if write:
            hub.require_platform()
        release = next((a for a in available(p.org, pid) if a["ID"] == app and a["Version"] == version), None)
        if not release or not release.get("Contract"):
            raise Forbidden("此版本不可用，请重新选择")
        unique = rel.fingerprint([app, version, release["Contract"]["Digest"]])
        q = ControlRecord.query.filter_by(org=p.org, project=p.id, kind=DEMO, subject=unique)
        row = q.first()
        if not write:
            return hub.ok(dict(edit=hub.platform(), example=row.data if row else None))
        if request.method == "DELETE":
            q.delete(synchronize_session=False)
        else:
            if request.form.get("approved") != "yes":
                raise ValueError("请确认图片已脱敏且获准展示")
            data = dict(image=image_data(request.files.get("image")), caption=hub.text(request.form.get("caption"), 100))
            if row:
                row.data, row.actor = data, current_user().id
            else:
                db.session.add(ControlRecord(org=p.org, project=p.id, actor=current_user().id,
                                             kind=DEMO, subject=unique, data=data))
        db.session.add(Activity(project=p.id, author=current_user().id, action="更新应用示例",
                                info=dict(app=app, version=version, removed=request.method == "DELETE")))
        db.session.commit()
        return hub.ok(True)
