"""Project-scoped adapter for the isolated licensing service. Never opens its ledger."""
import http.client
import json
import re
import socket
from datetime import datetime
from pathlib import Path

from flask import current_app, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import Activity, Project
from security import current_user, has_perm, permission_required
from services.asset_access import bridge_owner


class EdgeRequest(db.Model):
    __tablename__ = "ai_edge_request"
    id = db.Column(db.String(32), primary_key=True)
    org = db.Column(db.Integer, nullable=False)
    project = db.Column(db.Integer, index=True, nullable=False)
    actor = db.Column(db.Integer, nullable=False)
    payload = db.Column(db.JSON, nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pending")
    created = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class LocalHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(current_app.config["EDGE_PREVIEW_SOCKET"])


class Conflict(Exception):
    pass


def exchange(payload, endpoint='/v1/preview'):
    cfg = current_app.config
    if not cfg.get("EDGE_PREVIEW_SOCKET") or not cfg.get("EDGE_PREVIEW_TOKEN_FILE"):
        raise OSError("disabled")
    token = Path(cfg["EDGE_PREVIEW_TOKEN_FILE"]).read_text().strip()
    if len(token) < 40:
        raise OSError("disabled")
    conn = LocalHTTP("localhost", timeout=4)
    try:
        conn.request("POST", endpoint, json.dumps(payload).encode(),
                     {"Content-Type": "application/json", "Authorization": "Bearer " + token})
        reply = conn.getresponse()
        raw = reply.read(2_000_001)
        if len(raw) > 2_000_000 or reply.status not in (200, 409):
            raise OSError("bad response")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise OSError("invalid response")
        if reply.status == 409:
            raise Conflict(data.get("message", "请求冲突"))
        return data
    except (http.client.HTTPException, ValueError) as exc:
        raise OSError("unavailable") from exc
    finally:
        conn.close()


# No free-form proxy. Organization, project and actor always come from the session.
FIELDS = {
    "pool": ("streams",), "register": ("name", "group"),
    "group": ("device", "version", "group"),
    "grant": ("device", "version", "streams", "end"),
    "revoke": ("device", "version"), "export": ("device", "version"),
    "receipt": ("device", "version"),
}
PERMS = {"pool": "pool", "register": "manage", "group": "manage", "grant": "issue",
         "revoke": "issue", "export": "deliver", "receipt": "deliver"}


def command(body, scope):
    if not isinstance(body, dict) or not isinstance(body.get("action"), str) or body["action"] not in FIELDS:
        raise ValueError("无效的设备操作")
    op = body["action"]
    if op in ("grant", "revoke"):
        from services.organization_auth import current_context
        if not current_user().is_admin or current_context(current_user()) is not None:
            raise Forbidden("请由平台 admin 办理授权")
    if not has_perm(current_user(), "ai:edge:" + PERMS[op]) or (op == "pool" and not current_user().is_admin):
        raise Forbidden("缺少设备或授权操作权限")
    if body.keys() != {"action", "request", "revision", *FIELDS[op]}:
        raise ValueError("参数不完整或含有不支持的字段")
    for key, value in body.items():
        if key in ("revision", "version", "streams", "end"):
            if type(value) is not int or not (0 if key == "revision" else 1) <= value <= 2**53-1:
                raise ValueError("请检查路数、有效期与修订号")
        elif not isinstance(value, str) or not value.strip() or len(value) > 60 or not value.isprintable():
            raise ValueError("设备名称及分组须为 1 至 60 个可见字符")
    if not re.fullmatch("[0-9a-f]{32}", body["request"]):
        raise ValueError("请求号无效")
    return {**scope, **{k: v.strip() if isinstance(v, str) else v for k, v in body.items()}}


def finish(row, status):
    changed = EdgeRequest.query.filter_by(id=row.id, status="pending").update({"status": status})
    if changed:
        db.session.add(Activity(project=row.project, author=row.actor, action="测试设备授权",
                                info={"request": row.id, "operation": row.payload["action"], "status": status}))
    db.session.commit()


def attach_edge(bp, project_for):
    def scope(pid, owner=False):
        if bridge_owner():
            raise Forbidden("设备中心仅限控制台用户")
        p = project_for(pid, owner)
        if not p.org:
            raise Forbidden("请先选择已归属企业的项目")
        return dict(org=p.org, project=p.id, actor=current_user().id)

    @bp.get("/edge/projects")
    @permission_required("ai:edge:list")
    def edge_projects():
        if bridge_owner():
            raise Forbidden("设备中心仅限控制台用户")
        rows = []
        for p in Project.query.filter(Project.org.isnot(None)).order_by(Project.id).all():
            try:
                project_for(p.id)
            except Forbidden:
                continue
            rows.append(dict(id=p.id, name=p.name, manage=current_user().is_admin or p.owner == current_user().id))
        return jsonify(code=0, data=rows)

    @bp.get("/<int:pid>/edge/devices")
    @permission_required("ai:edge:list")
    def devices(pid):
        identity = scope(pid)
        try:
            data = exchange(dict(identity, action="state"))
            if data.get("preview") is not True:
                raise OSError("wrong service")
        except (OSError, Conflict):
            return jsonify(code=503, message="测试授权服务未连接，请稍后刷新"), 503
        pending = EdgeRequest.query.filter_by(**identity, status="pending").order_by(EdgeRequest.created).limit(20)
        data["pending"] = [{k: v for k, v in row.payload.items() if k not in identity} for row in pending]
        return jsonify(code=0, data=data)

    @bp.post("/<int:pid>/edge/license-requests")
    @permission_required("ai:edge:list")
    def license_requests(pid):
        identity = scope(pid, True)
        if current_app.config.get("EDGE_V4_PREVIEW"):
            raise Forbidden("原项目试用账本只读，请使用账户授权")
        if not current_app.config.get("EDGE_PREVIEW_WRITES"):
            raise Forbidden("测试授权操作未启用")
        payload = command(request.get_json(silent=True), identity)
        rid = payload["request"]
        row = db.session.get(EdgeRequest, rid)
        if row is None:
            row = EdgeRequest(id=rid, payload=payload, **identity)
            db.session.add(row)
            try:
                db.session.commit()  # durable intent before dispatch
            except IntegrityError:
                db.session.rollback()
                row = db.session.get(EdgeRequest, rid)
        else:
            # Only identical requests by the original operator can retry.
            if row.payload != payload:
                return jsonify(code=409, message="请求号冲突"), 409
        if not row or row.payload != payload or row.status == "rejected":
            return jsonify(code=409, message="请求号已使用，请刷新后复核"), 409
        if row.status != "accepted":
            try:
                check = exchange(dict(identity, action="lookup", request=rid))
                if check.get("found") is not True and exchange(payload).get("accepted") is not True:
                    raise OSError("not confirmed")
            except Conflict as exc:
                finish(row, "rejected")
                return jsonify(code=409, message=str(exc)), 409
            except OSError:
                return jsonify(code=503, message="结果待确认，请刷新后按原请求号核对"), 503
            finish(row, "accepted")
        return jsonify(code=0, data={"request": rid, "accepted": True})
