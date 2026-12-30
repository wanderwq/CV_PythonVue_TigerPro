"""V5.2 opt-in customer access. Legacy memberships never extend a managed identity."""
from flask import g, request, has_request_context
from werkzeug.exceptions import Forbidden

from models.project import ControlRecord

LABELS = dict(events="安防告警", sop="工位 SOP", data="数据集", annotate="数据标注",
              train="模型训练", apps="应用编排", devices="设备管理", deliver="应用下发",
              images="查看获准告警图片", pt="导入 PT", onnx="导入 ONNX")
PRESETS = {"安防值班":["events"], "SOP 主管":["sop"], "训练与编排":["data","annotate","train","apps"],
           "设备交付":["devices","deliver"]}


def profile(user=None):
    if not has_request_context():
        return None
    if user is None:
        user = g.get("current_user")
    if not user or user.is_admin or not getattr(user, "org_auth_migrated", False):
        return None
    key = "simple_customer_" + str(user.id)
    if key not in g:
        entry = ControlRecord.query.filter_by(project=0, kind="customer-member", subject=str(user.id)).one_or_none()
        value = None
        if entry:
            company = ControlRecord.query.filter_by(org=entry.org, project=0, kind="customer-config",
                                                    subject="company").one_or_none()
            if not company or not company.data.get("enabled", True) or not entry.data["enabled"] or user.dept_id != entry.org:
                raise Forbidden("企业成员已停用或归属已变化")
            value = describe(entry, company)
        setattr(g, key, value)
    return g.get(key)


def describe(entry, company):
    d = entry.data
    features = set(company.data["features"])
    if not d["manager"]:
        features.intersection_update(d["features"])
    return dict(d, org=entry.org, features=sorted(features), labels=LABELS)


def manager():
    p = profile()
    return bool(p and p["manager"])


def allowed(p, pid):
    return p["manager"] or p["all"] or pid in p["projects"]


def permissions(p):
    result = {"enterprise:workspace"}
    if p["reset"]:
        return result
    if p["manager"]:
        result.update(("ai:edge:activate", "ai:contracts:read", "enterprise:manage"))
    f = set(p["features"])
    # Project selector and workspace read use this legacy permission. Device APIs are gated below.
    result.add("ai:edge:list")
    if f.intersection({"events","sop"}):
        result.add("ai:edge:operate")
    if "devices" in f:
        result.add("ai:edge:manage")
    if "deliver" in f:
        result.add("ai:edge:deliver")
    if f.intersection({"pt","onnx","train","data","apps","deliver"}):
        result.add("ai:resource:list")
    for fmt in f.intersection({"pt","onnx"}):
        result.add("ai:resource:" + fmt)
    if f.intersection({"train","data","annotate"}):
        result.update("ai:training:" + k for k in ("list","query","add","edit"))
    if "data" in f:
        result.add("ai:training:remove")
    if f.intersection({"train","apps"}):
        result.update(("ai:model:list","ai:model:query"))
    if "apps" in f:
        result.update(("ai:pipeline:list","ai:pipeline:query","ai:pipeline:edit"))
    return result


def check_request(user):
    p = profile(user)
    if not p:
        return
    from flask_jwt_extended import get_jwt
    from services.organization_auth import current_context
    endpoint = (request.endpoint or "").split(".")[-1]
    if get_jwt().get("customerVersion") != user.auth_version:
        from werkzeug.exceptions import Unauthorized
        raise Unauthorized("成员权限已更新，请重新登录")
    if current_context(user) != p["org"]:
        raise Forbidden("请使用所属企业身份")
    if request.blueprint == "auth" or request.endpoint == "customers.password":
        return
    if p["reset"]:
        raise Forbidden("请先修改初始密码")
    f = set(p["features"])
    if request.blueprint == "v5_ops":
        if endpoint in {"sop_report","resolve_sop","sop_replay","schedule_sop"}:
            ok = "sop" in f
        elif endpoint in {"events","detail","act","messages"}:
            ok = "events" in f
        elif endpoint in {"devices","installer"}:
            ok = "devices" in f
        else:
            ok = p["manager"] and "events" in f
        if not ok:
            raise Forbidden("请联系企业管理员开通相应功能")
    if endpoint in {"edge_projects","devices","license_requests"} and request.blueprint != "v5_ops":
        raise Forbidden("请使用盒子管理")
    if endpoint in {"members","member_options","create"} and request.blueprint=="projects":
        raise Forbidden("请在企业管理维护项目与成员")
    if endpoint in {"plan_job","register","create_job","export_job","deploy_job"} and (
            "train" not in f or endpoint in {"create_job","export_job","deploy_job"}):
        raise Forbidden("请使用已授权的项目训练和发布入口")
    if endpoint in {"freeze","fork"} and "data" not in f:
        raise Forbidden("未开通数据集管理")
    if endpoint in {"usage_page","occupancy","change_v4","members","member_options","create"} and not p["manager"]:
        raise Forbidden("仅企业管理员可办理")
    if endpoint == "state_v4" and not p["manager"] and not f.intersection({"devices","deliver"}):
        raise Forbidden("无企业用量访问权")
    if (endpoint.startswith("fleet") or endpoint in {"claim_preview","retry_fleet","products"}) and not f.intersection({"devices","deliver"}):
        raise Forbidden("未开通设备功能")
    if request.blueprint == "v5_quality" and not f.intersection({"apps","train","deliver","annotate","data"}):
        raise Forbidden("未开通应用或数据功能")
    if request.blueprint == "training":
        write = request.method not in ("GET","HEAD")
        if endpoint.startswith("annotate_") or endpoint == "preview_annotation":
            ok = "annotate" in f and (not write or endpoint in {"annotate_labels_put","annotate_labels_delete"})
        elif "dataset" in endpoint or "did" in (request.view_args or {}):
            ok = "data" in f or (not write and bool(f.intersection({"train","annotate"})))
        else:
            ok = "train" in f
        if not ok:
            raise Forbidden("未开放该数据或训练操作")
    if endpoint in {"builds","enqueue_build","control_build","training_quality","training_sample","model_entry"} and "train" not in f:
        raise Forbidden("未开通训练")
    if endpoint in {"decide","grant","revoke","download","review"} and not p["manager"]:
        raise Forbidden("请交由管理员处理")


def project_write(p):
    if p["manager"]:
        return True
    action = request.endpoint.split(".")[-1]
    f = set(p["features"])
    if request.blueprint == "pipeline" or action in {"submit_composition","save_draft","save_wizard","create_indicator","review_release"}:
        return "apps" in f
    if action in {"enqueue_build","control_build","plan_job","register"}:
        return "train" in f
    if action in {"fleet","fleet_quote","claim_preview","fleet_file","retry_fleet"}:
        return bool(f.intersection({"devices","deliver"}))
    return action in {"freeze","fork"} and "data" in f
