"""Customer profile, sales approval, issuance and read-only statements."""
from flask import Blueprint, Response, current_app, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from security import current_user, permission_required
from services import account_preview, v5_contracts as sales, v5_statement
from services.edge_preview import Conflict
from services.organization_auth import current_context

v5_contracts_bp = Blueprint("v5_contracts", __name__, url_prefix="/api/v5/contracts")
read = permission_required("ai:contracts:read")


@v5_contracts_bp.before_app_request
def start_reconciliation():
    # After app initialization and worker fork, never in import or migration processes.
    v5_statement.start_worker(current_app._get_current_object())


@v5_contracts_bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


@v5_contracts_bp.errorhandler(Forbidden)
@v5_contracts_bp.errorhandler(ValueError)
@v5_contracts_bp.errorhandler(IntegrityError)
@v5_contracts_bp.errorhandler(Conflict)
@v5_contracts_bp.errorhandler(OSError)
def invalid(exc):
    db.session.rollback()
    if isinstance(exc, Forbidden):
        status, msg = 403, exc.description
    elif isinstance(exc, OSError):
        status, msg = 503, "授权服务暂不可用，请刷新后重试原操作"
    elif isinstance(exc, IntegrityError):
        status, msg = 409, "已存在相同记录或数据已变化，请刷新后核对"
    else:
        status, msg = (409 if isinstance(exc, Conflict) else 400), str(exc)
    return jsonify(code=status, message=msg), status


@v5_contracts_bp.get("/options")
@read
def options():
    return jsonify(code=0, data=sales.options())


@v5_contracts_bp.get("/<int:org>")
@read
def dashboard(org):
    return jsonify(code=0, data=sales.dashboard(org, sales.access(org)))


@v5_contracts_bp.post("/<int:org>/<action>")
@read
def change(org, action):
    roles = sales.access(org, write=True)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("请求格式不正确")
    if action in ("activate", "quote"):
        if current_context(current_user()) != org:
            raise Forbidden("请切换到目标客户组织后激活")
        scope = account_preview.account_info(org, 0, None)
        command = account_preview.validated(dict(body, Action=action), scope)
        return jsonify(code=0, data=account_preview.call(command))
    required = {"client": "manage", "template": "manage", "create": "manage", "pay": "manage",
                "review": "review", "freeze": "review", "correct": "review", "recheck": "review",
                "issue": "issue", "void": "issue", "appointment": "admin"}
    if required.get(action) not in roles:
        raise Forbidden("缺少此客户的运营岗位或对应操作权限")
    result = {}
    actions = dict(client=sales.client, template=sales.template, create=sales.create_contract,
                   appointment=sales.appointment)
    if action == "recheck":
        return jsonify(code=0, data=v5_statement.reconcile(org))
    if action in actions:
        actions[action](org, body)
    else:
        row = sales.required(org, "v5_contract", sales.text(body, "number", 60))
        if action == "freeze":
            sales.freeze(row, body.get("version"), sales.text(body, "reason", 160), current_user().id)
        elif action == "correct":
            sales.correction(row, body)
        elif row.data.get("frozen"):
            raise Conflict("该合同存在争议，请先完成更正复核。已部署的应用不受影响。")
        elif action == "pay":
            sales.register_payment(org, row, body)
        elif action == "review":
            sales.review(org, row, body)
        else:
            result = sales.dispatch(org, row, body, void=action == "void")
    db.session.commit()
    return jsonify(code=0, data=result)


@v5_contracts_bp.get("/<int:org>/statement")
@read
def statement(org):
    if "reconcile" not in sales.access(org):
        raise Forbidden("无权查看此客户的对账单")
    export = request.args.get("format") == "csv"
    offset = account_preview.integer(request.args.get("offset", default=0, type=int))
    data = v5_statement.statement(org, request.args.get("month"), offset, export)
    if export:
        return Response(v5_statement.csv_report(data), mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="statement-{org}-{data["month"]}.csv"'})
    return jsonify(code=0, data=data)
