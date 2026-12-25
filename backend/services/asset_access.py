"""Write ownership for datasets, training jobs, model weights and project drafts."""
import hashlib
import uuid
from pathlib import Path

from flask import current_app, has_request_context, request
from werkzeug.exceptions import BadRequest, Forbidden

from security import current_user

# Internal WSGI value set after Open API authentication. No HTTP header is trusted.
ENV_OWNER = "platform.open_key_owner"


def key_owner(key):
    # A deleted credential's numeric ID or display name may be reused. Derive
    # a separate opaque identifier, never store a key or its auth hash here.
    return "key:" + hashlib.sha256(("asset-owner:" + key.key_hash).encode()).hexdigest()


def bridge_owner():
    return request.environ.get(ENV_OWNER) if has_request_context() else None


def actor():
    if bridge_owner():
        return bridge_owner()
    user = current_user()
    if not user or getattr(user, "username", "") == "openapi_bridge":
        raise Forbidden("缺少可核验的资源归属身份")
    return f"user:{user.id}"


def restricted():
    return bool(bridge_owner()) or not current_user().is_admin


def own_flags(row):
    owner = bridge_owner()
    return {"ownedByMe": owner == row.owner_ref} if owner else {}


def catalog_readonly(row):
    if not getattr(row, "public_base", False):
        return False
    from services.tenant_scope import current
    return current() is not None or bool(bridge_owner())


def require_catalog_admin(row):
    if catalog_readonly(row):
        raise Forbidden("公共基础模型仅允许平台管理员在全部组织身份下管理和导出")


def require_owner(row):
    require_catalog_admin(row)
    if restricted() and (not row.owner_ref or row.owner_ref != actor()):
        raise Forbidden("仅资源创建者或平台管理员可修改或删除，历史无归属资源请联系管理员")


def confirm_delete(row):
    require_owner(row)
    if not bridge_owner():
        return
    data = request.get_json(silent=True)
    name = row.model_name if hasattr(row, "model_name") else row.name
    if (not isinstance(data, dict) or data.get("confirm") is not True
            or type(data.get("confirmId")) is not int or data["confirmId"] != row.id
            or not isinstance(name, str) or not name.strip() or data.get("confirmName") != name):
        raise BadRequest("请核对当前资源编号与完整名称，并明确确认删除")


def model_namespace(owner):
    from services.tenant_scope import current
    org = current()
    namespace = owner if org is None else f"org:{org}/{owner}"
    return "_owned/" + hashlib.sha256(namespace.encode()).hexdigest()


def new_model_folder(owner):
    return model_namespace(owner) + "/" + uuid.uuid4().hex


def check_weight(value, *, upload=False):
    """A model must not adopt or delete somebody else's managed file."""
    from services.tenant_scope import current
    if not value or (not restricted() and current() is None):
        return
    folder = Path(current_app.config["MODEL_FOLDER"]).resolve() / model_namespace(actor())
    if not isinstance(value, str):
        raise BadRequest("权重路径格式错误")
    path = Path(current_app.config["UPLOAD_FOLDER"]).resolve() / value
    if (not path.is_relative_to(folder) or path.resolve() != path or ".." in path.parts
            or path == folder or (path.parent == folder and not path.is_dir())
            or (upload and not path.is_file())):
        raise Forbidden("只能使用本人上传的权重文件")
