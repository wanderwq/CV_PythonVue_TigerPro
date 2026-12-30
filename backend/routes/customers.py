"""Customer onboarding and explicit per-enterprise grants. No role or menu writes."""
import re
import secrets

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import Forbidden

from extensions import db
from models import Dept, User
from models.organization import OrgMembership
from models.project import Project, ControlRecord
from security import current_user, login_required
from services import customer_policy as policy, v5_contracts as sales
from services.edge_preview import Conflict
from services.organization_auth import active_org, audit, bump, current_context

bp = Blueprint("customers", __name__, url_prefix="/api/customers")


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.errorhandler(Forbidden)
@bp.errorhandler(IntegrityError)
@bp.errorhandler(ValueError)
@bp.errorhandler(Conflict)
@bp.errorhandler(OSError)
def error(exc):
    db.session.rollback()
    if isinstance(exc, Forbidden):
        code, message = 403, exc.description
    elif isinstance(exc, OSError):
        code, message = 503, "结果待确认，请按原合同核对，切勿另开新单"
    elif isinstance(exc, IntegrityError):
        code, message = 409, "记录已存在，请刷新核对"
    else:
        code, message = (409 if isinstance(exc, Conflict) else 400), str(exc)
    return jsonify(code=code, message=message), code


def ok(**data):
    return jsonify(code=0, data=data)


def form():
    sales.enabled(True)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError("请检查提交内容")
    return data


def platform():
    sales.enabled()
    if not sales.platform():
        raise Forbidden("请使用云端 admin 返回平台管理后办理")


def company(org):
    sales.enabled()
    if not active_org(org) or not (sales.platform() or current_context(current_user()) == org and
                                (current_user().is_admin or policy.manager())):
        raise Forbidden("无此客户管理权限")
    config = sales.required(org, "customer-config", "company")
    if not config.data.get("enabled", True) and request.method != "GET" and request.endpoint != "customers.customer_status":
        raise Forbidden("客户已停用")
    return config


def features(data, available):
    f = data.get("features")
    if not isinstance(f, list) or not all(isinstance(k, str) and k in available for k in f):
        raise ValueError("含有未开通的功能")
    if "images" in f and "events" not in f:
        raise ValueError("查看图片需同时开启安防告警")
    return sorted(set(f))


def add_person(org, data, rights):
    username = sales.text(data, "username", 48)
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{2,47}", username) or User.query.filter(
            db.func.lower(User.username) == username.lower()).first():
        raise ValueError("登录名已占用或格式有误，请使用字母开头的 3 到 48 位账号")
    password = secrets.token_urlsafe(16)
    user = User(username=username, nickname=sales.text(data,"name",32), dept_id=org, org_auth_migrated=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    db.session.add(OrgMembership(user_id=user.id, org_id=org, is_primary=True))
    sales.insert(org, "customer-member", str(user.id), dict(rights, reset=True, version=1), current_user().id)
    audit(current_user().id, user.id, "CUSTOMER_MEMBER_ADD", dict(org=org, rights=rights))
    return user, password


def project(org, user, name):
    if Project.query.filter_by(org=org, name=name).first():
        raise ValueError("项目名称已存在")
    item = Project(name=name, owner=user.id, owner_ref="user:"+str(user.id), org=org)
    db.session.add(item)
    db.session.flush()
    audit(current_user().id, user.id, "CUSTOMER_PROJECT_CREATE", dict(org=org, project=item.id))
    return item.id


@bp.get("")
@login_required
def customers():
    platform()
    configs = ControlRecord.query.filter_by(kind="customer-config",project=0).order_by(ControlRecord.id.desc())
    rows = []
    for r in configs:
        if not active_org(r.org):
            continue
        order = sales.records(r.org,"v5_contract").order_by(ControlRecord.id.desc()).first()
        rows.append(dict(r.data, org=r.org, number=order.subject if order else "",
                         status=order.data["status"] if order else "filed"))
    templates = [dict(id=t.id,name=t.subject,**sales.package(t.data)) for t in sales.records(0,"template")]
    return ok(rows=rows, labels=policy.LABELS, templates=templates)


@bp.post("")
@login_required
def create_customer():
    platform()
    data = form()
    title = sales.text(data,"company",64)
    if Dept.query.filter_by(dept_name=title).first():
        raise ValueError("企业名称已存在，请核对客户清单")
    allowed = features(data, policy.LABELS)
    org = Dept(dept_name=title, ancestors="0", parent_id=0)
    db.session.add(org)
    db.session.flush()
    user, password = add_person(org.id, data, dict(manager=True, all=True, projects=[], features=allowed, enabled=True))
    pid = project(org.id,user,"默认项目")
    sales.insert(org.id, "workspace", "default-project", dict(project=pid), current_user().id)
    sales.insert(org.id, "customer-config", "company",
                 dict(company=title, administrator=user.id, username=user.username, features=allowed,
                      delivery=sales.text(data,"delivery",30), version=1),current_user().id)
    sales.client(org.id, dict(company=title,contact=user.nickname))
    if data.get("order"):
        sales.create_contract(org.id,data)
        if data.get("proof"):
            row = sales.required(org.id,"v5_contract",data["number"].strip())
            sales.register_payment(org.id,row,dict(proof=data["proof"],version=1))
    db.session.commit()
    return ok(org=org.id, project=pid, username=user.username, password=password)


@bp.post("/<int:org>/issue")
@login_required
def issue(org):
    platform()
    company(org)
    data = form()
    if data.get("confirm") is not True:
        raise Forbidden("请确认客户、合同与收款凭证")
    row = sales.required(org,"v5_contract",sales.text(data,"number",60))
    if row.data.get("frozen") or data.get("version") != row.data["version"]:
        raise Conflict("合同冻结或内容已变化，请核对原单")
    if row.data["status"] == "paid":
        sales.review(org,row,dict(approved=True, direct=True,version=data["version"]))
        db.session.refresh(row)
    result = sales.dispatch(org,row,dict(version=row.data["version"],direct=True))
    db.session.commit()
    return ok(**result)


def members(org, config):
    for r in sales.records(org,"customer-member").order_by(ControlRecord.id):
        u = db.session.get(User,int(r.subject))
        if u and u.del_flag == "0":
            yield dict(policy.describe(r,config), id=u.id,username=u.username,name=u.nickname,
                       active=u.status=="0" and r.data["enabled"])


@bp.get("/<int:org>")
@login_required
def detail(org):
    config = company(org)
    projects = [dict(id=p.id,name=p.name) for p in Project.query.filter_by(org=org)]
    return ok(company=config.data, members=list(members(org,config)), projects=projects,
              labels=policy.LABELS, presets=policy.PRESETS)


@bp.post("/<int:org>/projects")
@login_required
def create_project(org):
    config = company(org)
    data = form()
    user = db.session.get(User,config.data["administrator"])
    pid = project(org,user,sales.text(data,"name",100))
    db.session.commit()
    return ok(id=pid)


@bp.post("/<int:org>/members")
@login_required
def member(org):
    config = company(org)
    data = form()
    rights = dict(features=features(data,config.data["features"]), manager=False, all=data.get("all",True),
                  projects=data.get("projects",[]), enabled=data.get("enabled",True))
    ids = {p.id for p in Project.query.filter_by(org=org)}
    if (type(rights["all"]) != bool or type(rights["enabled"]) != bool or not isinstance(rights["projects"],list)
            or not all(type(i)==int and i in ids for i in rights["projects"])):
        raise ValueError("请核对项目范围和成员状态")
    rights["projects"] = [] if rights["all"] else sorted(set(rights["projects"]))
    result = {}
    if "id" in data:
        entry = sales.required(org,"customer-member",str(data["id"]))
        if entry.data["manager"]:
            raise Forbidden("请勿修改企业管理员身份")
        user = db.session.get(User,int(entry.subject))
        if user.dept_id != org or user.is_admin:
            raise Forbidden("成员归属不符")
        before = entry.data
        sales.save(entry,data.get("version"),**rights)
        user.status = "0" if rights["enabled"] else "1"
        bump(user)
        audit(current_user().id,user.id,"CUSTOMER_MEMBER_CHANGE",dict(org=org,before=before,after=rights))
    else:
        if not rights["enabled"]:
            raise ValueError("请创建有效成员")
        user, password = add_person(org,data,rights)
        result = dict(username=user.username,password=password)
    db.session.commit()
    return ok(**result)


@bp.post("/password")
@login_required
def password():
    user = current_user()
    p = policy.profile()
    data = form()
    if not p or not p["reset"]:
        raise Forbidden("该账号无需首登改密")
    new = data.get("password")
    if not isinstance(new,str) or not 10 <= len(new) <= 100 or user.check_password(new):
        raise ValueError("请设置与初始密码不同的 10 至 100 位密码")
    entry = sales.required(p["org"],"customer-member",str(user.id))
    sales.save(entry,p["version"],reset=False)
    user.set_password(new)
    bump(user)
    audit(user.id,user.id,"CUSTOMER_PASSWORD_SET",dict(org=p["org"]))
    db.session.commit()
    return ok(saved=True)


@bp.get("/migration")
@login_required
def migration():
    platform()
    rows = []
    for u in User.query.filter(User.id != 1, User.del_flag=="0"):
        if ControlRecord.query.filter_by(kind="customer-member",subject=str(u.id)).first():
            continue
        projects = [dict(id=p.id,name=p.name,org=p.org,owner=p.owner==u.id)
                    for p in Project.query.all() if u.id in (p.members or []) or p.owner==u.id]
        rows.append(dict(username=u.username,enabled=u.status=="0",projects=projects,
                         orgs=[m.org_id for m in OrgMembership.query.filter_by(user_id=u.id)],
                         roles=[r.role_name for r in u.roles],change="保留原范围，不授予企业管理或发码权限"))
    return ok(rows=rows)


@bp.post("/<int:org>/status")
@login_required
def customer_status(org):
    """Suspend or reopen a managed tenant without resetting individual revocations or the ledger."""
    platform()
    data = form()
    config = company(org)
    enabled = data.get("enabled")
    if type(enabled) != bool or data.get("confirm") != config.data["company"]:
        raise ValueError("请核对企业名称和目标状态")
    sales.save(config,data.get("version"),enabled=enabled)
    for entry in sales.records(org,"customer-member"):
        user = db.session.get(User,int(entry.subject))
        if not user or user.dept_id != org or user.is_admin:
            raise Forbidden("人员归属有变化，请先核对")
        if not enabled and user.status == "0":
            sales.save(entry,entry.data["version"],suspended=True)
            user.status="1"
        elif enabled and entry.data.get("suspended") and entry.data["enabled"]:
            sales.save(entry,entry.data["version"],suspended=False)
            user.status="0"
        bump(user)
    audit(current_user().id,config.data["administrator"],"CUSTOMER_STATUS",dict(org=org,enabled=enabled))
    db.session.commit()
    return ok(enabled=enabled)
