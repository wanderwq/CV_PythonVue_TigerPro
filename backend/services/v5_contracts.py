"""Direct contracts. Fiscal approval lives in TigerPro; only the ledger changes rights."""
from datetime import date
import hashlib
import secrets
import time

from flask import current_app
from werkzeug.exceptions import Forbidden

from extensions import db
from models import User
from models.project import ControlRecord
from security import current_user, has_perm
from services import account_preview
from services.asset_access import bridge_owner
from services.edge_preview import Conflict
from services.organization_auth import current_context, active_org, operation_org_ids, org_map

ROLES = ("manage", "review", "issue")
METRICS = ("Hours", "GB", "Devices", "Streams", "Models")
PURPOSES = ("开通", "扩容", "续期", "扩容并续期")


def records(org, kind):
    return ControlRecord.query.filter_by(org=org, project=0, kind=kind)


def insert(org, kind, subject, data, actor):
    row = ControlRecord(org=org, project=0, kind=kind, subject=subject, data=data, actor=actor)
    db.session.add(row)
    return row


def required(org, kind, key):
    row = records(org, kind).filter_by(subject=key).first()
    if not row:
        raise ValueError("客户或业务记录不存在，请刷新")
    return row


def text(data, key, limit=80):
    value = data.get(key)
    if not isinstance(value, str) or not value.isprintable() or not 0 < len(value.strip()) <= limit:
        raise ValueError(f"请填写完整信息，单项限 {limit} 字且不能含控制字符")
    return value.strip()


def platform():
    user = current_user()
    return user.is_admin and current_context(user) is None


def enabled(write=False):
    cfg = current_app.config
    if bridge_owner() or not cfg.get("EDGE_V4_PREVIEW") or (write and not cfg.get("EDGE_PREVIEW_WRITES")):
        raise Forbidden("当前环境或入口未开放合同操作")


def scope(role, org):
    user = current_user()
    perm = "ai:contracts:" + role
    return has_perm(user, perm) and (user.is_admin or org in (operation_org_ids(user, perm) or set()))


def access(org, write=False):
    enabled(write)
    user = current_user()
    if not active_org(org):
        raise Forbidden("客户不可用")
    if platform():
        return set(ROLES) | {"reconcile", "admin"}
    # Customer administrators cannot turn themselves into sellers by editing a role.
    # Sales functions require both an explicit platform appointment AND menu + scope.
    appointment = records(org, "v5_appointment").filter_by(subject=str(user.id)).first()
    roles = {r for r in ROLES if appointment and r in appointment.data["roles"] and scope(r, org)}
    if not scope("read", org) or (current_context(user) != org and not roles):
        raise Forbidden("无权查询此客户")
    roles.discard("issue")
    if user.is_admin:
        roles.clear()
    if scope("reconcile", org):
        roles.add("reconcile")
    return roles


def options():
    enabled()
    user = current_user()
    context = current_context(user)
    ids = set(org_map()) if platform() else {context}
    if not platform():
        ids.update(x.org for x in ControlRecord.query.filter_by(
            project=0, kind="v5_appointment", subject=str(user.id)) if x.data["roles"])
    rows = []
    for org in sorted(ids - {None}):
        try:
            roles = access(org)
        except Forbidden:
            continue
        rows.append(dict(id=org, name=org_map()[org].dept_name, roles=sorted(roles)))
    return dict(customers=rows, writable=bool(current_app.config.get("EDGE_PREVIEW_WRITES")),
                actor=user.id, platform=platform())


def save(row, version, **changes):
    # Compare a scalar version, not serialized JSON (MySQL and SQLite differ).
    if type(version) is not int or row.data["version"] != version:
        raise Conflict("记录已变化，请刷新后再操作")
    value = dict(row.data, **changes, version=version + 1)
    changed = ControlRecord.query.filter(
        ControlRecord.id == row.id, ControlRecord.data["version"].as_integer() == version
    ).update({"data": value}, synchronize_session=False)
    if changed != 1:
        raise Conflict("记录已变化，请刷新后再操作")
    return value


def audit(org, key, action, **fields):
    insert(org, "v5_contract_log", secrets.token_hex(16),
           dict(key=key, action=action, at=int(time.time()), **fields), current_user().id)


def appointment(org, body):
    if not platform():
        raise Forbidden("只有全部组织视图下的平台管理员可任命运营人员")
    roles = body.get("roles")
    if not isinstance(roles, list) or any(r not in ROLES for r in roles):
        raise ValueError("岗位无效")
    login = text(body, "username", 64)
    user = User.query.filter_by(username=login).first()
    if not user or (roles and (user.del_flag != "0" or user.status != "0")):
        raise ValueError("账号不存在或已停用")
    key = str(user.id)
    row = records(org, "v5_appointment").filter_by(subject=key).first()
    changes = dict(roles=sorted(set(roles)), username=user.username)
    if row:
        save(row, body.get("version"), **changes)
    else:
        insert(org, "v5_appointment", key, dict(changes, version=1), current_user().id)
    audit(org, key, "任命运营岗位", roles=changes["roles"])


def client(org, body):
    data = dict(company=text(body, "company", 100), contact=text(body, "contact"))
    row = records(org, "v5_client").filter_by(subject="profile").first()
    if row:
        save(row, body.get("version"), **data)
    else:
        insert(org, "v5_client", "profile", dict(data, version=1), current_user().id)
    audit(org, "profile", "登记客户", **data)


def package(data):
    limits = data.get("Limits")
    if not isinstance(limits, dict) or set(limits) != set(METRICS):
        raise ValueError("请完整填写五项额度")
    return dict(Months=account_preview.integer(data.get("Months"), 1, 120),
                Limits={m: account_preview.integer(limits[m], -1) for m in METRICS})


def template(org, body):
    name = text(body, "name", 40)
    insert(org, "v5_template", name, package(body), current_user().id)
    audit(org, name, "新增套餐模板")


def create_contract(org, body):
    profile = required(org, "v5_client", "profile").data
    number = text(body, "number", 60)
    owner, service = text(body, "owner"), text(body, "service", 300)
    start, end = text(body, "start", 10), text(body, "end", 10)
    try:
        if date.fromisoformat(start) > date.fromisoformat(end) or len(start) != 10 or len(end) != 10:
            raise ValueError()
    except ValueError:
        raise ValueError("请核对合同的起止日期") from None
    purpose = body.get("purpose")
    if purpose not in PURPOSES:
        raise ValueError("请选择授权用途")
    p = package(body)
    if purpose == "续期" and any(p["Limits"].values()):
        raise ValueError("仅续期时五项增量均应为零")
    if purpose != "续期" and not any(p["Limits"].values()):
        raise ValueError("没有新增权益，请选择续期")
    author = current_user().id
    source = body.get("templateId")
    if source is not None:
        template_row = db.session.get(ControlRecord, account_preview.integer(source, 1, 2**31 - 1))
        if (not template_row or template_row.project or
                (template_row.org, template_row.kind) not in ((0, "template"), (org, "v5_template")) or
                p != package(template_row.data)):
            raise ValueError("模板已变化，请核对后重新选取或切换为自定义")
    snapshot = dict(number=number, owner=owner, service=service, start=start, end=end,
                    company=profile["company"], purpose=purpose, status="draft", creator=author,
                    templateId=source, version=1, **p)
    insert(org, "v5_contract", number, snapshot, author)
    audit(org, number, "录入合同")


def register_payment(org, row, body):
    if row.data["status"] not in ("draft", "rejected"):
        raise Conflict("仅草稿或退回的合同可登记收款")
    proof = text(body, "proof", 160)
    save(row, body.get("version"), status="paid", proof=proof, cashier=current_user().id, reason="")
    audit(org, row.subject, "登记线下收款", proof=proof)


def review(org, row, body):
    d = row.data
    if d["status"] != "paid":
        raise Conflict("合同尚未登记收款或已审核")
    actor = current_user().id
    direct = platform() and body.get("direct") is True
    if not direct and actor in {d["creator"], d["cashier"]}:
        raise Forbidden("录入人、收款登记人均不能复核自己的合同")
    approved = body.get("approved")
    if type(approved) is not bool:
        raise ValueError("请选择审核结论")
    reason = "" if approved else text(body, "reason", 160)
    save(row, body.get("version"), reviewer=actor, direct=direct, reason=reason,
         status="approved" if approved else "rejected")
    audit(org, row.subject, ("管理员直接确认" if direct else "复核通过") if approved else "复核退回", reason=reason)


def ledger(org, action, **kw):
    return account_preview.call(dict(Org=org, Project=0, Actor=current_user().id, Action=action, **kw))


def handover_allowed(command, cashier):
    """An inactive operator cannot replay a pending ledger intent in person."""
    if not platform() or current_user().id in (cashier, command["Actor"]):
        return False
    prior = db.session.get(User, command["Actor"])
    return prior is not None and (prior.del_flag != "0" or prior.status != "0")


def dispatch(org, row, body, void=False):
    """Persist command identity before calling the Unix socket; replay the same intent on timeout."""
    if not platform():
        raise Forbidden("仅平台 admin 可发码和作废")
    d = row.data
    if body.get("version") != d["version"]:
        raise Conflict("请刷新再操作")
    actor = current_user().id
    pending = "voiding" if void else "issuing"
    action = "voidCode" if void else "issue"
    if d["status"] == pending:
        if d["command"]["Actor"] != actor:
            if not handover_allowed(d["command"], d["cashier"]):
                raise Forbidden("请由上次经办人重试未确认的操作")
            # Keep the original actor, request ID and quota snapshot for ledger deduplication.
            # Record the actual operator separately, before the call that can time out.
            audit(org, row.subject, "接手未确认的作废" if void else "接手未确认的发码",
                  previousActor=d["command"]["Actor"], request=d["command"]["Request"],
                  reason=text(body, "handoverReason", 160))
            db.session.commit()
    else:
        if d["status"] not in (("issued",) if void else ("approved", "voided")):
            raise Conflict("未通过复核、已发放或状态已变化")
        if actor == d["cashier"] and not d.get("direct") and body.get("direct") is not True:
            raise Forbidden("收款登记人不能发码或作废，请另一名经办人处理")
        command = dict(Actor=actor, Org=org, Project=0, Action=action, Request=secrets.token_hex(16),
                       Revision=ledger(org, "state")["Revision"])
        if void:
            command.update(ID=d["issue"])
            reason = text(body, "reason", 160)
        else:
            command.update(package(d))
            reason = ""
        d = save(row, d["version"], status=pending, command=command)
        audit(org, row.subject, "申请作废" if void else "申请发码", request=command["Request"], reason=reason)
        db.session.commit()
    cmd = d["command"]
    try:
        result = account_preview.call(cmd)
    except Conflict as exc:
        # A ledger conflict is a *definite* rejection. An I/O timeout is not.
        if str(exc) == "账户已变化，请刷新后重新核对":
            latest = ledger(org, "state")["Revision"]
            save(row, d["version"], command=dict(cmd, Revision=latest))
            db.session.commit()
        elif void and str(exc) == "仅可作废本客户尚未激活的授权码":
            save(row, d["version"], command=None, status="issued")
            audit(org, row.subject, "作废被账本拒绝", request=cmd["Request"])
            db.session.commit()
        raise
    answer = {}
    if void:
        save(row, d["version"], status="voided", command=None)
    else:
        code = result.get("Code")
        if not isinstance(code, str) or not code.startswith("C4-"):
            raise OSError("missing issue result")
        answer["code"] = code
        save(row, d["version"], status="issued", command=None, suffix=code[-6:], issue=cmd["Request"],
             codeHash=hashlib.sha256(code.encode()).hexdigest())
    audit(org, row.subject, "作废成功" if void else "发码成功", request=cmd["Request"])
    return answer


def dashboard(org, roles):
    s = ledger(org, "state")
    if not isinstance(s.get("Codes"), list):
        raise OSError("invalid account state")
    codes = {x["Request"]: x for x in s["Codes"] if x.get("Request")}
    staff = bool(roles.intersection(ROLES))
    rows = []
    for row in records(org, "v5_contract").order_by(ControlRecord.id.desc()):
        d = dict(row.data)
        d.pop("codeHash", None)
        cmd = d.pop("command", None)
        if cmd:
            d["pendingActor"] = cmd["Actor"]
            d["canHandover"] = handover_allowed(cmd, d["cashier"])
        if d["status"] == "issued":
            live = codes.get(d.get("issue"))
            if not live:
                d["status"] = "disputed"
            elif live["Redeemed"]:
                d.update(status="activated", activated=live["Redeemed"])
        if not staff:
            d.pop("frozenBy", None)
            d.pop("dispute", None)
            if d["status"] not in ("activated", "issued", "voided", "disputed"):
                continue
            for key in ("proof", "cashier", "reviewer", "creator", "owner", "reason", "issue"):
                d.pop(key, None)
        rows.append(d)
    data = dict(rows=rows, account={k: s[k] for k in ("Revision", "Until", "Limits", "Used", "Reserved")},
                roles=sorted(roles), activate=(org == current_context(current_user()) and
                                                has_perm(current_user(), "ai:edge:activate")))
    latest = records(org, "v5_reconcile").order_by(ControlRecord.id.desc()).first()
    if latest:
        data["lastCheck"] = {k: latest.data[k] for k in ("at", "revision", "issues", "manual")}
    if staff:
        profile = records(org, "v5_client").first()
        data["client"] = profile.data if profile else {}
        data["templates"] = [dict(id=r.id, name=r.subject, **package(r.data))
                             for r in [*records(org, "v5_template"), *records(0, "template")]]
        data["logs"] = [dict(actor=r.actor, **r.data) for r in records(org, "v5_contract_log")
                        .order_by(ControlRecord.id.desc()).limit(100)]
    if "admin" in roles:
        data["appointments"] = [r.data for r in records(org, "v5_appointment")]
    return data


def guard_activation(org, code):
    """Both activation forms must honor a disputed contract, without storing a cleartext code."""
    digest = hashlib.sha256(code.encode()).hexdigest()
    for row in records(org, "v5_contract").filter(ControlRecord.data["frozen"].as_boolean().is_(True)):
        d = row.data
        if d["status"] != "issued":
            continue
        known = d.get("codeHash")
        # Initial V5 contracts predate the fingerprint. Fail closed for a matching suffix.
        if (known and secrets.compare_digest(known, digest)) or (not known and d.get("suffix") == code[-6:]):
            raise Forbidden("该授权码所属合同正在核对，暂时无法激活。已激活的应用不受影响。")


def freeze(row, version, reason, actor, revision=None):
    if row.data.get("frozen"):
        raise Conflict("该合同已冻结")
    if row.data["status"] in ("issuing", "voiding"):
        raise Conflict("发码或作废仍在确认中，请先核对原操作")
    ref = secrets.token_hex(16)
    save(row, version, frozen=True, frozenBy=actor, dispute=ref)
    insert(row.org, "v5_contract_log", ref, dict(
        key=row.subject, action="争议冻结", at=int(time.time()), reason=reason, dispute=ref,
        revision=revision, issue=row.data.get("issue")), actor)


def correction(row, body):
    d = row.data
    if not d.get("frozen"):
        raise Conflict("合同未冻结")
    if d["frozenBy"] == current_user().id:
        raise Forbidden("请由另一名复核人确认更正并解冻")
    dispute = required(row.org, "v5_contract_log", d["dispute"])
    if dispute.data["key"] != row.subject:
        raise Conflict("无法核对原争议记录")
    reason, proof = text(body, "reason", 160), text(body, "reference", 120)
    save(row, body.get("version"), frozen=False, frozenBy=None, dispute=None)
    # This is an immutable business correction. Only the ledger can change a balance.
    audit(row.org, row.subject, "更正并解冻", reason=reason, reference=proof, dispute=d["dispute"],
          issue=d.get("issue"), revision=dispute.data.get("revision"))
