"""Console-only visual reasoning. No local detector, weight or training dependency."""

import base64
import json
import re
import threading
import time
from datetime import datetime

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    HTTPException,
    NotFound,
    TooManyRequests,
)

from extensions import db
from models.vl import VLConfig, VLRecord
from security import current_user, has_perm, permission_required
from services import vl_analysis as engine
from services.organization_auth import current_context
from services.vl_catalog import BUILTINS, GROUPS

vl_bp = Blueprint("vl", __name__, url_prefix="/api/ai/vl")
slots = threading.BoundedSemaphore(3)


@vl_bp.errorhandler(HTTPException)
def failure(error):
    db.session.rollback()
    return jsonify(code=error.code, message=error.description), error.code


def ok(data):
    return jsonify(code=0, data=data)


def body():
    return engine.mapping(request.get_json(silent=True))


def org():
    return current_context(current_user())


def prefix():
    return str(org() or 0) + ":"


def editor():
    return has_perm(current_user(), "ai:vl:edit") and (
        org() is not None or current_user().is_admin
    )


def check_edit():
    if not editor():
        raise Forbidden("需要当前组织的大模型配置权限")


def validate_code(code):
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,39}", code):
        raise BadRequest("编码使用 3–40 位大写字母、数字或下划线，以字母开头")


def load(key):
    return db.session.get(VLConfig, prefix() + key)


def new_state(code):
    versions = []
    if code in BUILTINS:
        versions.append(dict(BUILTINS[code], version="V1.0", change="内置版本"))
    return {"versions": versions, "draft": None, "enabled": True}


def describe(code, row):
    state = row.value if row else new_state(code)
    versions = state["versions"]
    return {
        "active": versions[-1] if versions else None,
        "code": code,
        "enabled": state["enabled"],
        "draft": state["draft"] if editor() else None,
        "revision": row.revision if row else 0,
    }


def settings():
    row = load("_defaults")
    return {
        "options": row.value if row else engine.DEFAULTS,
        "revision": row.revision if row else 0,
    }


def save(key, row, data, value):
    if data.get("revision") != (row.revision if row else 0):
        raise Conflict("配置已更新，请刷新后重试")
    if not row:
        row = VLConfig(key=prefix() + key)
        db.session.add(row)
    row.value = value
    try:
        db.session.commit()
    except (StaleDataError, IntegrityError) as exc:
        raise Conflict("配置已更新，请刷新后重试") from exc
    return row


@vl_bp.get("/catalog")
@permission_required("ai:vl:list")
def catalog():
    scope = prefix()
    rows = {
        r.key[len(scope) :]: r
        for r in VLConfig.query.filter(VLConfig.key.startswith(scope)).all()
    }
    items = [
        describe(k, rows.get(k))
        for k in dict.fromkeys([*BUILTINS, *sorted(rows)])
        if k != "_defaults"
    ]
    cfg = engine.provider()
    return ok(
        {
            "groups": GROUPS,
            "items": [i for i in items if i["active"] or i["draft"]],
            "canEdit": editor(),
            "ready": bool(cfg),
            "model": cfg[1] if cfg else None,
            "defaults": settings(),
            "system": engine.SYSTEM,
        }
    )


@vl_bp.put("/settings")
@permission_required("ai:vl:list")
def set_options():
    check_edit()
    data = body()
    save(
        "_defaults",
        load("_defaults"),
        data,
        engine.options(engine.mapping(data.get("options"))),
    )
    return ok(settings())


@vl_bp.get("/algorithms/<code>")
@permission_required("ai:vl:list")
def versions(code):
    validate_code(code)
    row = load(code)
    if not row and code not in BUILTINS:
        raise NotFound()
    return ok(
        dict(
            describe(code, row),
            versions=(row.value if row else new_state(code))["versions"],
        )
    )


@vl_bp.put("/algorithms/<code>")
@permission_required("ai:vl:list")
def edit(code):
    check_edit()
    validate_code(code)
    data = body()
    row = load(code)
    state = dict(row.value) if row else new_state(code)
    history = state["versions"]
    action = data.get("action")
    if action == "draft":
        if data.get("create") and (row or history):
            raise Conflict("算法编码已存在")
        scene = engine.validate_scene(code, data)
        state["draft"] = dict(
            scene,
            change=engine.string(data.get("change", ""), 160, "变更说明", False),
            version=f"V1.{len(history)}",
            author=current_user().id,
        )
    elif action == "publish" and state["draft"]:
        state["versions"] = [
            *history,
            dict(
                state["draft"],
                at=datetime.now().isoformat(timespec="seconds"),
                publishedBy=current_user().id,
            ),
        ]
        state["draft"] = None
    elif action == "toggle" and history:
        state["enabled"] = not state["enabled"]
    else:
        raise BadRequest("请先保存草稿或选择有效操作")
    return ok(describe(code, save(code, row, data, state)))


def resolve(code, version):
    validate_code(code)
    row = load(code)
    state = row.value if row else new_state(code)
    versions = state["versions"]
    if version == "draft" and editor() and state["draft"]:
        return dict(state["draft"], version=state["draft"]["version"] + " 草稿")
    if not state["enabled"] or not versions:
        raise BadRequest("算法未启用或未发布")
    if version and version != versions[-1]["version"]:
        if editor():
            for item in versions:
                if item["version"] == version:
                    return item
        raise Conflict("版本不可用，请刷新页面")
    return versions[-1]


def task_for(data):
    definitions = settings()
    task = engine.compile_task(data, resolve, definitions["options"])
    for item in data.get("scenes", []):
        if "revision" in item:
            row = load(item["code"])
            if item["revision"] != (row.revision if row else 0):
                raise Conflict("算法已更新，请重新预览")
    return task


@vl_bp.post("/preview")
@permission_required("ai:vl:list")
def preview():
    return ok(task_for(body()))


@vl_bp.post("/analyze")
@permission_required("ai:vl:list")
def analyze():
    if request.form.get("confirm") != "yes":
        raise BadRequest("请先确认向云端发送选定画面")
    try:
        data = engine.mapping(json.loads(request.form.get("task", "")))
    except ValueError as exc:
        raise BadRequest("任务格式无效") from exc
    task = task_for(data)
    file = request.files.get("file")
    source = data.get("source")
    if not file or source not in ("image", "camera", "video"):
        raise BadRequest("缺少有效输入")
    if source == "camera" and not all(
        has_perm(current_user(), p) for p in ("camera:query", "camera:list")
    ):
        raise Forbidden("无摄像头访问权限")
    name = engine.string(data.get("name"), 180, "来源名称")
    owner, scope = current_user().id, org()
    db.session.remove()  # Never hold a pooled connection while waiting for a model.
    if not slots.acquire(blocking=False):
        raise TooManyRequests("视觉服务繁忙，请稍后重试")
    try:
        image = engine.prepare_image(file.stream, task["roi"])
        started = time.monotonic()
        result = engine.analyze(image, task)
        result["elapsedMs"] = round((time.monotonic() - started) * 1000)
    finally:
        slots.release()
    row = VLRecord(
        owner=owner,
        org=scope,
        name=name,
        source=source,
        snapshot=task,
        result=result,
        image=image,
    )
    db.session.add(row)
    db.session.commit()
    return ok(detail(row))


def private():
    return VLRecord.query.filter_by(owner=current_user().id, org=org())


def summary(row):
    return {
        "id": row.id,
        "name": row.name,
        "source": row.source,
        "created": row.created.isoformat(timespec="seconds"),
        "model": row.result["model"],
        "status": row.result["status"],
        "checks": row.result["checks"],
        "reviewed": len(row.reviews),
        "total": max(1, len(row.result["targets"])),
        "revision": row.revision,
    }


def detail(row):
    return dict(
        summary(row),
        result=row.result,
        task=row.snapshot,
        reviews=row.reviews,
        image="data:image/jpeg;base64," + base64.b64encode(row.image).decode("ascii"),
    )


@vl_bp.get("/records")
@permission_required("ai:vl:list")
def records():
    query = private()
    if request.args.get("source"):
        query = query.filter_by(source=request.args["source"])
    page = query.order_by(VLRecord.id.desc()).paginate(
        page=max(1, request.args.get("page", 1, int)), per_page=15, error_out=False
    )
    return ok({"rows": [summary(row) for row in page.items], "total": page.total})


@vl_bp.get("/records/<int:rid>")
@permission_required("ai:vl:list")
def record(rid):
    return ok(detail(private().filter_by(id=rid).first_or_404()))


@vl_bp.put("/records/<int:rid>")
@permission_required("ai:vl:list")
def review(rid):
    row = private().filter_by(id=rid).first_or_404()
    data = body()
    if data.get("revision") != row.revision:
        raise Conflict("复核记录已更新，请重新打开")
    idx = data.get("index")
    if type(idx) is not int or not 0 <= idx < max(1, len(row.result["targets"])):
        raise BadRequest("复核目标无效")
    if data.get("decision") not in ("确认判断", "判断有误", "无法判断"):
        raise BadRequest("复核意见无效")
    row.reviews = {
        **row.reviews,
        str(idx): {
            "decision": data["decision"],
            "note": engine.string(data.get("note", ""), 500, "备注", False),
            "at": datetime.now().isoformat(timespec="seconds"),
        },
    }
    try:
        db.session.commit()
    except StaleDataError as exc:
        raise Conflict("复核记录已更新，请重新打开") from exc
    return ok(detail(row))
