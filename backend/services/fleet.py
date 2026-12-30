"""Project-bound hardware commands. Only the pinned appliance can settle a reservation."""
import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import time
import struct

from flask import Response, current_app, jsonify, request
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import AppPublication, FleetJob, FleetNode, DeviceClaim, ControlRecord, Activity
from services import billing, enrollment, packing_sop
from services import app_capabilities as caps, customer_policy
from security import current_user, has_perm, permission_required
from services import account_preview as account, builds, publications, resource_hub
from services.hardware_envelope import identity, pack, unpack

TRUST = Path("/trust")
MAINTENANCE = {"reboot", "upgrade", "restore"}
MANAGE = {"bind", "move", "group", "unbind"} | MAINTENANCE
SITE_ONLY = {"camera", "editCamera", "deleteCamera", "probe", "task", "start", "stop", "deleteTask"}
OPERATE = SITE_ONLY | {"watch"}
DELIVER = {"deploy", "rollback", "uninstall"}
KEY = re.compile("[a-f0-9]{32}")


def now():
    return int(time.time())


def folder():
    path = Path(current_app.instance_path) / "fleet"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


@contextmanager
def serial():
    with (folder() / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db.session.expire_all()
        try:
            yield
        except account.Conflict as error:
            db.session.rollback()
            raise ValueError(str(error)) from error


def peer(device, pid=None, org=None):
    if not isinstance(device, str) or not KEY.fullmatch(device):
        raise ValueError("请填写盒端的完整注册码")
    if current_app.config.get("EDGE_P6_PREVIEW"):
        cert, claim = enrollment.lookup(TRUST,device)
        if claim:
            if pid is not None and (org,pid)!=(claim.org,claim.project):
                raise Forbidden("设备不属于此项目")
            return cert, claim.org, claim.project
    cert = TRUST / (device + ".pem")
    scope = cert.with_suffix(".scope")
    if not cert.is_file() or not scope.is_file() or identity(cert) != device:
        raise Forbidden("设备证书尚未登记到此项目")
    owner, project = map(int, scope.read_text().split())
    if pid is not None and (org, pid) != (owner, project):
        raise Forbidden("设备不属于此项目")
    return cert, owner, project


def access(op, *, reconcile=False):
    # A previously signed offline receipt may still need settlement. Never
    # create, resume or re-export an old camera/task mutation.
    if not reconcile and (op in SITE_ONLY or (op == "watch" and not current_user().is_admin)):
        raise Forbidden("摄像头和任务请在盒端边缘平台操作")

    policy = customer_policy.profile()
    if policy and not policy['manager'] and op not in ('bind','group','deploy'):
        raise Forbidden("请由企业管理员确认该操作")
    if op not in MANAGE | DELIVER | OPERATE:
        raise ValueError("未知设备操作")
    perm = "manage" if op in MANAGE else "deliver" if op in DELIVER else "operate"
    if not has_perm(current_user(), "ai:edge:" + perm):
        raise Forbidden("无操作权限")
    if op in ("reboot", "upgrade", "restore") and not current_user().is_admin:
        raise Forbidden("仅管理员可执行设备维护")


def text(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > 90:
        raise ValueError("请完整填写设备操作信息")
    return value.strip()


def prepare(body, scope, state, device, rid, integrated=False):
    op = text(body, "op")
    access(op)
    data = dict(Action=op, Request=rid, Revision=state["Revision"], Device=device)
    extra = {}
    if op == "bind":
        data.update(Name=text(body, "Name"), Group=text(body, "Group"))
    elif op=="move":
        data.update(Destination=account.integer(body.get("destination"),1))
    elif op in ("probe", "deleteCamera", "editCamera"):
        data.update(ID=text(body, "ID"))
        if op == "editCamera":
            data.update(Name=text(body, "Name"))
    elif op in ("watch", "upgrade", "restore", "reboot"):
        if op != "watch" and body.get("confirm") != device:
            raise ValueError("请核实要维护的设备编号")
        if op in ("upgrade", "restore") and not integrated:
            # Only administrators with direct host access can stage agent releases.
            release = TRUST / op
            version = (release / "version").read_text().strip()
            if not re.fullmatch(r"\d+\.\d+\.\d+", version):
                raise ValueError("版本无效")
            extra.update(version=version)
    else:
        for key in account.ACTIONS[op][1] - {"Device"}:
            data[key] = False if key == "Offline" else body.get(key)
        data = account.validated(data, scope)
    if op in ("camera", "editCamera"):
        alias = text(body, "source")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", alias):
            raise ValueError("请填写盒端视频源别名，禁止上传摄像头地址或密码")
        extra["source"] = alias
    if op in ("deploy", "rollback"):
        app = data["App"]
        if "Contract" not in app:
            raise ValueError("请先完成芯片构建并发布应用")
        extra.update(app=app["ID"])
    data.update(scope, Hardware=device)
    return data, extra


def running_breakdown(status):
    """Only expose aggregate counts for the applications on this device."""
    rows = status.get("workload")
    if not isinstance(rows, dict) or not isinstance(status.get("usage"),dict):
        return {}
    result = {}
    for key, count in status["usage"].items():
        row = rows.get(key)
        if not isinstance(row,dict):
            continue
        counts = {k:row.get(k,0) for k in ("tasks","video","image","other","queued")}
        if all(type(v) is int and 0<=v<=64 for v in counts.values()) and sum(counts.values())-counts["queued"]==count:
            result[key] = counts
    return result


def native_version(node, registration):
    ver = node.status.get("version") or ((registration.info or {}).get("version") if registration else "")
    if not isinstance(ver, str) or not re.fullmatch(r"7\.[0-9]{1,6}\.[0-9]{1,6}", ver):
        return ()
    return tuple(map(int, ver.split(".")))


def supports_native(node, registration):
    return bool(native_version(node, registration))


def native_incompatibility(app_id, node, registration):
    version = native_version(node, registration)
    if app_id.startswith("p5-native-mix-") and version < (7, 5, 2):
        return "组合应用需要边缘平台 7.5.2 或更高兼容版本，请联系管理员升级后重新预检"
    if not version:
        return "设备平台版本不支持内置应用，请联系管理员升级后重试"
    return ""


def runtime_issue(app, node, registration):
    runtime = (app.get("Contract") or {}).get("Runtime")
    if not app:
        return ""
    if runtime not in caps.RUNTIMES:
        return "未知运行类型，请重新发布兼容版本"
    if runtime == caps.TEMPLATE_REVIEW and native_version(node, registration) < (7, 10, 1):
        return "包含复核问题变量的应用需要边缘平台 7.10.1 或更高版本"
    if runtime == caps.REVIEW and native_version(node, registration) < (7, 10, 0):
        return "专用检测与视觉复核需要边缘平台 7.10.0 或更高版本"
    if runtime == caps.TARGETS:
        if app["ID"] not in caps.SAM3_IDS:
            return "只有 SAM3 检测或分割应用支持目标词限制"
        if native_version(node, registration) < (7, 10, 1):
            return "限定目标词的 SAM3 应用需要边缘平台 7.10.1 或更高版本"
    if runtime in caps.NATIVE_RUNTIMES:
        return native_incompatibility(app["ID"], node, registration)
    if runtime == packing_sop.CUSTOM and native_version(node,registration)<(7,8,0):
        return "自定义包装工序需要边缘平台 7.8.0 或更高版本"
    if runtime == packing_sop.RUNTIME and native_version(node, registration) < (7, 7, 0):
        return "包装齐套 SOP 需要边缘平台 7.7.0 或更高兼容版本，请升级后刷新设备状态"
    return ""


def check_installed_apps(state, device, version):
    target = tuple(map(int, version.split(".")))
    box = next((b for b in state.get("Boxes", []) if b["ID"] == device), None)
    contracts = [(a.get("Contract") or {}) for a in (box.get("Apps") or {}).values()] if box else []
    if target < (7, 10, 1) and any(c.get("Runtime") == caps.TEMPLATE_REVIEW for c in contracts):
        raise ValueError("请先卸载包含复核问题变量的应用并确认回执后再回退")
    if target < (7, 10, 1) and any(c.get("Runtime") == caps.TARGETS for c in contracts):
        raise ValueError("请先卸载限定目标词的 SAM3 应用并确认回执后再回退")
    if target < (7, 10, 0) and any(c.get("Runtime") == caps.REVIEW for c in contracts):
        raise ValueError("请先卸载此设备上的专用检测复核应用并确认回执后再回退")
    if target < (7, 8, 0) and any(c.get("Runtime")==packing_sop.CUSTOM for c in contracts):
        raise ValueError("请先卸载此设备上的自定义包装应用并确认回执后再回退")
    if target < (7,7,0) and any(c.get("Runtime") == packing_sop.RUNTIME for c in contracts):
        raise ValueError("目标版本不支持包装齐套 SOP，请先卸载此设备上的 SOP 应用并确认回执后再回退")
    if target < (6, 4, 0) and any(c.get("Advanced") or "polygon" in c.get("Region", {}).get("Options", [])
                                    for c in contracts):
        raise ValueError("目标版本无法执行已安装应用的现场参数")


def delivery_manifest(app):
    if app["Contract"]["Runtime"] in caps.NATIVE_RUNTIMES:
        return publications.native_checked(app)
    pub = AppPublication.query.filter_by(digest=app["Contract"]["Digest"]).first()
    manifest = publications.checked(pub)
    if (manifest["runtime"] != app["Contract"]["Runtime"] or manifest["models"] != app["Models"]
            or manifest["version"] != app["Version"]):
        raise ValueError("已发布版本与应用清单不一致")
    return manifest


def download_size(app):
    """Upper bound on model components only. Box caches and actual RAM use are unknown."""
    manifest = delivery_manifest(app)
    files = {row["sha256"]: row["size"] for row in manifest.get("components", [])}
    for dep in manifest["dependencies"]:
        files[dep["bmodel"]] = (builds.folder(dep["build"]) / "det.bmodel").stat().st_size
    if sum(files[d] for d in {dep["bmodel"] for dep in manifest["dependencies"]}) > 32 * 1024**2:
        raise ValueError("单次设备交付最多支持 32 MB 专用模型，请拆分应用")
    return sum(files.values())


def resource_snapshot(node, app_id, size):
    """A recent heartbeat provides advice, never a new entitlement or admission rule."""
    result = dict(componentBytes=size, fresh=False)
    if not node or not node.seen or now() - node.seen >= 25:
        return result
    status = node.status
    sampled = status.get("resources")
    if not isinstance(sampled, dict):
        sampled = {}
    stamp = sampled.get("sampledAt", node.seen)
    if type(stamp) not in (int, float) or not -3 <= now() - stamp < 25:
        return result
    result.update(fresh=True, sampledAt=stamp)
    for key in ("availableMiB", "memoryMiB", "activeStreams", "warmingStreams", "maxStreams",
                "cycleMs", "budgetMs", "equivalentMs", "detectorMs", "branchMs"):
        value = sampled.get(key)
        if key in ("memoryMiB", "availableMiB") and value is None:
            value = status.get(key)
        if key == "branchMs" and isinstance(value, dict):
            value = value.get(app_id)
        if type(value) in (int, float) and 0 <= value < 2**53:
            result[key] = value
    return result


def validate_schedule(due, at):
    # Previously accepted orders may arrive late. Only guard new submissions.
    if due and due <= at:
        raise ValueError("预约时间已过，请重新选择未来时间或明确取消预约后再提交")


def payload(job):
    info = job.detail
    data = info["order"]
    cmd = dict(info["extra"], id=job.id, device=job.device, seq=job.seq,
               op=data["Action"], target=data.get("ID", ""))
    if job.op in ("deploy", "rollback"):
        app = data["App"]
        manifest = delivery_manifest(app)
        files = {}
        size = 0
        for dep in manifest["dependencies"]:
            sha = dep["bmodel"]
            if sha in files:
                continue
            path = builds.folder(dep["build"]) / "det.bmodel"
            size += path.stat().st_size
            if size > 32 * 1024**2:
                raise ValueError("单次设备交付最多支持 32 MB 模型")
            files[sha] = base64.b64encode(path.read_bytes()).decode()
        cmd.update(manifest=manifest, files=files)

    if cmd.get("suite"):
        if job.op == "reboot":
            cmd["op"] = "restartSuite"
        elif job.op in ("upgrade", "restore"):
            raw = (TRUST / "suite" / (cmd["version"] + ".tgz")).read_bytes()
            if len(raw)>16*1024**2 or hashlib.sha256(raw).hexdigest()!=cmd["packageDigest"]:
                raise ValueError("整包发生变化，请重新预检")
            cmd["suiteBlob"] = base64.b64encode(raw).decode()
    elif job.op in ("upgrade", "restore"):
        release = TRUST / job.op
        cmd["bundle"] = {name: base64.b64encode((release / name).read_bytes()).decode()
                         for name in ("agent.py", "detector.py", "envelope.py", "console.py", "index.html")}
    return cmd


def requires_site_window(node, registration=None):
    # 7.6.0 is the first integrated V5 release. A missing health section on
    # a newer version is not evidence that it may use the legacy protocol.
    return ("v5Health" in node.status or bool(node.status.get("_v5Maintenance"))
            or native_version(node, registration) >= (7, 6, 0))


def maintenance_window(node, version, due=0, *, expected=None):
    status = node.status
    health = status.get("v5Health")
    at = now()
    if not node.seen or not 0 <= at-node.seen < 25 or not status.get("suiteSession"):
        raise ValueError("请等待盒端上报最新维护会话后重试")
    if not isinstance(health,dict) or health.get("ready") is not True or health.get("blockers"):
        raise ValueError("设备健康检查未通过，请先停止任务、巡检和文件作业并完成事件同步")
    approval = health.get("approval")
    if (not isinstance(approval,dict) or approval.get("version") != version
            or not isinstance(approval.get("session"),str) or not KEY.fullmatch(approval["session"])
            or type(approval.get("until")) != int or approval["until"] <= max(at,due)):
        raise ValueError(f"请在盒端批准 {version} 版本维护，执行时间须处于许可有效期内")
    permit = dict(version=version, session=approval["session"])
    if expected is not None and (expected.get("v5Approval") != permit
            or expected.get("session") != status["suiteSession"]
            or expected.get("until",0) <= at):
        raise ValueError("原维护许可或会话已变化，请核对原订单后重新办理")
    return permit, approval["until"]


def check_maintenance_order(node, job):
    if job.op not in MAINTENANCE:
        return
    extra = job.detail["extra"]
    claim = db.session.get(DeviceClaim, node.id)
    if claim and claim.frozen:
        raise ValueError("设备已冻结，维护暂停")
    if requires_site_window(node,claim) or "v5Approval" in extra:
        if (node.pending != job.id or job.project != node.project or
                job.detail["order"].get("Org") != node.org or not extra.get("suite")
                or "v5Approval" not in extra):
            raise ValueError("此维护订单缺少现场许可，请核对后重新办理")
        maintenance_window(node,extra.get("version"),job.due,expected=extra)


def resume(node, job, cert):
    if job.state != "preparing":
        return
    check_maintenance_order(node, job)
    data = job.detail["order"]
    cmd = payload(job)
    try:
        account.call(data)
    except account.Conflict as error:
        job.state, job.reason, node.pending = "failed", str(error)[:150], None
        db.session.commit()
        raise
    intent = account.call(dict(Action="intent", Hardware=node.id, Device=node.id, ID=job.id,
                               Actor=job.author, Org=node.org, Project=node.project))
    cmd.update(box=intent["Desired"], customer=node.org, project=node.project)
    packet = pack(TRUST, cert, cmd)
    tmp = folder() / (job.id + ".tmp")
    tmp.write_bytes(packet)
    os.replace(tmp, folder() / job.id)
    job.state = "offline" if job.detail["offline"] else "queued"
    db.session.commit()


def assignment(node):
    """Only the last acknowledged ownership change fences a device's active project.

    A move order belongs to the *source* project and names its destination separately.
    Never fall back to an older local bind after an unbind or a later transfer.
    """
    last = (FleetJob.query.filter_by(device=node.id, state="done")
            .filter(FleetJob.op.in_(("bind", "move", "unbind")))
            .order_by(FleetJob.seq.desc(), FleetJob.created.desc(), FleetJob.id.desc()).first())
    if not last or last.op == "unbind":
        return None
    order = last.detail.get("order") or {}
    target = order.get("Destination") if last.op == "move" else last.project
    if target != node.project or order.get("Org", node.org) != node.org:
        return None
    return last


def binding_record(node):
    return ControlRecord.query.filter_by(org=node.org, project=node.project,
        kind="v5binding", subject=node.id).first()


def binding_matches(node, last, binding, old=None):
    if not last or not isinstance(binding, str) or not KEY.fullmatch(binding):
        return False
    if old and old.data.get("order") == last.id:
        return old.data.get("binding") == binding
    # First signed sync after an ownership change must have a fresh local binding.
    # Retain compatibility with a V4 box's very first enrollment.
    if any(record.data.get("binding") == binding for record in
           ControlRecord.query.filter_by(kind="v5binding", subject=node.id)):
        return False
    from services.v5_events import Entry
    return not Entry.query.filter_by(device=node.id, binding=binding).first()


def owns_event(node, case):
    last = assignment(node)
    record = binding_record(node)
    return bool(last and record and record.data.get("order") == last.id and
                record.data.get("binding") == case.binding and case.org == node.org and
                case.project == node.project and case.device == node.id)


def approved_events(status, events, *, samples=False):
    """Only events captured within the current, explicitly authorized interval."""
    consent = status.get("mediaConsent") or {}
    if not isinstance(consent, dict) or consent.get("alerts") is not True:
        return []
    epoch = consent.get("epoch")
    if not isinstance(epoch, str) or not epoch or (samples and consent.get("returnSamples") is not True):
        return []
    stamp = now()
    return [event for event in events if isinstance(event, dict) and event.get("epoch") == epoch
            and type(event.get("time")) is int and stamp-86400 <= event["time"] <= stamp+90
            and (not samples or event.get("returnSamples") is True)]


def check_sample_permission(node, event):
    if not node or not node.seen or now()-node.seen >= 25 or not approved_events(node.status, [event], samples=True):
        raise Forbidden("需设备在线且现场已明确允许本次告警图片同步和样本回流")
    claim = db.session.get(DeviceClaim, node.id)
    if claim and claim.frozen:
        raise Forbidden("设备已冻结")


def cancel_unclaimed(scope, job):
    # An old preparing command may have been reserved before a crash. Do not
    # resume its write, and never release a sent or exported packet on timeout.
    if job.state == "preparing" and job.op in SITE_ONLY | MAINTENANCE:
        try:
            account.call(dict(scope, Action="intent", Hardware=job.device, Device=job.device, ID=job.id))
        except account.Conflict as exc:
            if str(exc) == "待确认操作不存在":
                return
            raise
    elif job.state != "queued":
        raise ValueError("已发出或已导出的订单请先核对原回执")
    rev = account.call(dict(scope, Action="state"))["Revision"]
    account.call(dict(scope, Action="hardwareFail", Device=job.device, Hardware=job.device, ID=job.id,
                      Request=os.urandom(16).hex(), Revision=rev))


def require_quote(body, state):
    # Older clients still perform ledger validation. A reviewed batch advances one
    # ledger revision per accepted order. Any other write forces another review.
    if "quoteRevision" in body and body["quoteRevision"] != state["Revision"]:
        raise ValueError("额度或设备配置已变化，请重新核对后再确认")


def public(job):
    return dict(id=job.id, device=job.device, legacy=job.op in SITE_ONLY, offline=bool(job.detail.get("offline")), author=job.author, op=job.op, state=job.state,
                created=job.created, due=job.due, reason=job.reason, seq=job.seq, batch=job.detail.get("batch",job.id),
                verify=job.state=="sent" and now()-max(job.due,job.created)>180,
                suite=bool(job.detail.get("extra",{}).get("suite")),appId=job.detail["order"].get("App",{}).get("ID"),version=job.detail["order"].get("App",{}).get("Version"),
                app=job.detail["order"].get("App",{}).get("Name"),streams=job.detail["order"].get("App",{}).get("Streams"))


def submit(scope, body, *, rollout=None, link_order=None):
    if not isinstance(body, dict):
        raise ValueError("请求格式错误")
    access(text(body, "op"))
    device = text(body, "device").removeprefix("SE7-")
    rid = text(body, "request")
    if not KEY.fullmatch(rid):
        raise ValueError("请求号无效")
    pid, org = scope["Project"], scope["Org"]
    if body.get("op")=="bind" and device.startswith("PAIR-"):
        device=enrollment.resolve(TRUST,device,scope,body.get("application"))
    cert = peer(device, pid, org)[0]
    registration=db.session.get(DeviceClaim,device)
    if registration and registration.frozen:
        raise ValueError("设备丢失或冻结，请联系管理员核实")
    if body.get("op")=="bind" and registration and (registration.proof or not (TRUST / (device+".scope")).exists()) and not body["device"].startswith("PAIR-"):
        raise ValueError("请使用现场管理页的注册码")
    node = db.session.get(FleetNode, device)
    if not node:
        node = FleetNode(id=device, org=org, project=pid, seq=0, status={})
        db.session.add(node)
    if (node.org, node.project) != (org, pid):
        raise Forbidden("设备已登记")
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    job = db.session.get(FleetJob, rid)
    if job:
        if (job.device, job.author, job.detail["hash"], job.project) != (device, scope["Actor"], fingerprint, pid):
            raise ValueError("请求号冲突")
        if link_order is not None:
            link_order(job)
            db.session.commit()
        else:
            resume(node, job, cert)
        return public(job)
    if body.get("op")!="bind" and body.get("seq",node.seq)!=node.seq:
        raise ValueError("设备配置已更新，请刷新后重新操作")
    if body.get("op")!="bind" and body.get("localRevision",node.status.get("_local",0))!=node.status.get("_local",0):
        raise ValueError("现场配置已更新，请刷新")
    if node.pending:
        raise ValueError("请先等待上一次操作完成或上传离线回执")
    state = account.call(dict(scope, Action="state"))
    require_quote(body, state)
    if body["op"] in MAINTENANCE and requires_site_window(node,registration) and not supports_native(node,registration):
        raise ValueError("设备维护版本未知，请先恢复完整心跳")
    data, extra = prepare(body, scope, state, device, rid, supports_native(node,registration))
    if (body["op"] == "deploy" and data["App"].get("Contract", {}).get("Runtime") in (*caps.REVIEW_RUNTIMES, caps.TARGETS)
            and (not body.get("reviewedDigest") or
                 any(type(body.get(k)) != int for k in ("quoteRevision", "seq", "localRevision")))):
        if data["App"]["Contract"]["Runtime"] == caps.TARGETS:
            raise ValueError("请先核对目标词限制和设备后再下发")
        raise ValueError("请先核对复核模型、发图条件和目标设备后再下发")
    if body.get("reviewedDigest") and body["reviewedDigest"] != data.get("App",{}).get("Contract",{}).get("Digest"):
        raise ValueError("应用依赖已变化，请重新选择版本并核对")
    work = running_breakdown(node.status)
    if data["Action"] in ("upgrade","restore","reboot") and any(d["queued"] for d in work.values()):
        raise ValueError("设备有排队中的视频作业，请在盒端完成或取消后再维护")
    if data["Action"] == "deploy" and work.get(extra["app"],{}).get("queued"):
        raise ValueError("该应用仍有排队中的视频作业，请完成或取消后再变更版本")
    if data["Action"] in ("unbind", "uninstall"):
        removing = data.get("ID") if data["Action"] == "uninstall" else None
        if any(n for k, n in node.status.get("usage", {}).items() if removing is None or k == removing):
            raise ValueError("请在盒端停止关联任务与服务，待状态同步后重试")
    reason = runtime_issue(data.get("App") or {}, node, registration)
    if reason:
        raise ValueError(reason)
    if data["Action"] in ("upgrade", "restore", "reboot") and supports_native(node,registration):
        session = node.status.get("suiteSession")
        if not session:
            raise ValueError("该设备尚未启用融合版整包维护")
        if any(node.status.get("usage", {}).values()):
            raise ValueError("设备正在推理，请先停用相关任务或服务")
        version = node.status["version"]
        if data["Action"]=="upgrade":
            if rollout:
                version=rollout["version"]
            else:
                release = TRUST / "suite" / ("target-" + device)
                if not release.is_file():
                    release = TRUST / "suite" / "latest"
                if not release.is_file():
                    raise ValueError("融合版升级包尚未就绪")
                version=release.read_text().strip()
        if data["Action"]=="restore":
            version=node.status.get("previousSuite","")
        if not re.fullmatch(r"7[.]\d+[.]\d+",version):
            raise ValueError("没有可用的整包版本")
        if data["Action"]=="upgrade" and tuple(map(int,version.split(".")))<=tuple(map(int,node.status["version"].split("."))):
            raise ValueError("当前已是最新版本")
        extra.update(suite=True,session=session,version=version)
    if data["Action"] in ("upgrade", "restore"):
        version = extra["version"]
        check_installed_apps(state, device, version)
        if extra.get("suite"):
            f=TRUST / "suite" / (version+".tgz")
            if not f.is_file() or f.stat().st_size>16*1024**2:
                raise ValueError("整包版本未就绪")
            extra.update(packageDigest=hashlib.sha256(f.read_bytes()).hexdigest())
    if data["Action"]=="unbind":
        box=next((b for b in state["Boxes"] if b["ID"]==device),None)
        if box and (box["Apps"] or node.status.get("impact")) and body.get("confirm")!=device:
            raise ValueError("解绑将停止全部任务并移除全部应用，请输入完整设备编号确认")
    if data["Action"] in ("upgrade","restore","reboot","watch"):
        if not node.seen or now()-node.seen>=25:
            raise ValueError("设备已离线，恢复在线后再操作")
        extra["until"] = now()+120
    extra.update(localRevision=node.status.get("_local",0))
    due = account.integer(body.get("due", 0), 0, now() + 86400 * 30)
    validate_schedule(due, now())
    offline = body.get("offline", False)
    if type(offline) != bool or (offline and due) or (due and body["op"] not in ("deploy","upgrade","restore","reboot")):
        raise ValueError("仅在线下发或设备维护可预约")
    if offline and body["op"] in ("reboot", "watch", "upgrade", "restore"):
        raise ValueError("维护及预览需在线操作")
    if due and due >= data.get("App", {}).get("Policy", {}).get("Expires", 2**53):
        raise ValueError("预约已超出资源有效期")
    if data["Action"] in ("bind","deploy"):
        extra.update(until=min(state["Until"], data.get("App",{}).get("Policy",{}).get("Expires", 2**53)))
    if due and body["op"] in ("upgrade","restore","reboot"):
        extra["until"]=due+120
    if due and due >= state["Until"]:
        raise ValueError("预约时间超过套餐有效期")
    if data["Action"] in MAINTENANCE and (rollout or requires_site_window(node,registration)):
        if not extra.get("suite"):
            raise ValueError("设备不支持现场维护许可")
        permit, end = maintenance_window(node,extra["version"],due)
        extra["v5Approval"] = permit
        extra["until"] = min(extra["until"], end)
    node.pending = rid
    job = FleetJob(id=rid, device=device, project=pid, author=scope["Actor"], op=body["op"],
                   seq=node.seq + 1, created=now(), due=due, state="preparing",
                   detail=dict(order=data, extra=extra, offline=offline, hash=fingerprint, batch=str(body.get("batch") or rid)[:32]))
    db.session.add(job)
    # Persist the exact request before contacting the independent quota ledger.
    payload(job)
    # Reading a model or waiting behind another order can outlast a short appointment.
    validate_schedule(due, now())
    if link_order is not None:
        # Persist the frozen rollout slot, pending device and order in the same
        # transaction, before any external ledger call can reserve the operation.
        link_order(job)
    db.session.commit()
    resume(node, job, cert)
    return public(job)


def settle(node, job, receipt, status):
    if not receipt or receipt.get("id") != job.id:
        return
    if receipt.get("seq") != job.seq or receipt.get("op") != job.detail["order"]["Action"] or type(receipt.get("ok")) != bool:
        raise ValueError("回执与操作不匹配")
    ok = receipt["ok"]
    suite=job.detail.get("extra",{}).get("suite")
    if ok and suite and (not status.get("suiteSession") or status["suiteSession"]==job.detail["extra"]["session"]):
        return
    if ok and not suite and job.op == "reboot" and (not status.get("boot") or status["boot"] == receipt.get("boot")):
        return
    if ok and not suite and job.op == "reboot":
        intent = account.call(dict(Action="intent", Hardware=node.id, Device=node.id, ID=job.id,
                                   Actor=job.author, Org=node.org, Project=node.project))
        for key, task in intent["Desired"]["Tasks"].items():
            if task["Running"] and not status.get("frames", {}).get(key):
                if now()-job.created < 180:
                    return
                receipt = dict(receipt, reason="系统已重启，部分任务未恢复推理")
                ok = False
                break
    if ok and job.op in ("upgrade", "restore") and status.get("version") != job.detail["extra"]["version"]:
        return
    scope = dict(Org=node.org, Project=node.project, Actor=job.author)
    if not job.detail.get("ack"):
        revision = account.call(dict(scope, Action="state"))["Revision"]
        ack = dict(scope, Action="hardwareOK" if ok else "hardwareFail", Device=node.id, Hardware=node.id,
                   Request=os.urandom(16).hex(), ID=job.id, Revision=revision)
        job.detail = dict(job.detail, ack=ack)
        db.session.commit()
    try:
        account.call(job.detail["ack"])
    except account.Conflict:
        job.detail = dict(job.detail, ack=None)
        db.session.commit()
        raise
    if ok and job.op in ("move","unbind"):
        from services import v5_events
        record = binding_record(node)
        if record:
            sc = dict(org=node.org, project=node.project, device=node.id, binding=record.data["binding"])
            policy = v5_events.log(sc,"policy").filter_by(uid="current").first()
            if policy and policy.data.get("enabled"):
                v5_events.revoke(sc,v5_events.clean(policy.data.get("epoch")),0,now(),"设备已迁移或解绑")
                policy.data = dict(policy.data,enabled=False)
        archive = ControlRecord.query.filter_by(org=node.org,project=node.project,
            kind="events",subject=node.id).first()
        if archive:
            archive.data = {"events":[]}
    if ok and job.op=="move":
        job.detail = dict(job.detail, assignedAt=now())
        claim=db.session.get(DeviceClaim,node.id)
        if not claim:
            claim=DeviceClaim(id=node.id,org=node.org,seq=job.seq,expiry=0)
            db.session.add(claim)
        claim.project=node.project=job.detail["order"]["Destination"]
        node.status={"_local":node.status.get("_local",0)}
    if ok and job.op in ("bind","unbind"):
        claim=db.session.get(DeviceClaim,node.id)
        if claim:
            claim.proof=None
            claim.expiry=0
            claim.seq=job.seq
    if ok and job.op == "unbind":
        # Clear telemetry with the binding. Only a new signed enrollment at
        # this acknowledged sequence can claim a non-pinned device.
        node.status = {"_released": job.seq, "_local": node.status.get("_local",0),
                       "version":node.status.get("version","")}
        if claim and not (TRUST / (node.id+".scope")).exists():
            claim.info = dict(claim.info or {}, released=job.seq)
    node.pending, node.seq = None, job.seq
    job.state = "done" if ok else "failed"
    job.reason = "" if ok else str(receipt.get("reason") or "盒端执行失败")[:150]
    db.session.commit()
    (folder() / job.id).unlink(missing_ok=True)


def message(cert, device):
    if not request.content_length or request.content_length > 2_000_000:
        raise ValueError("设备消息大小无效")
    obj = unpack(TRUST, cert, request.get_data())
    if obj.get("device") != device:
        raise ValueError("回执设备身份无效")
    return obj


CHUNK = 2 * 1024**2


def components(job):
    app = job.detail["order"].get("App") or {}
    if (app.get("Contract") or {}).get("Runtime") not in caps.NATIVE_RUNTIMES:
        return []
    return publications.native_checked(app)["components"]


def segment(job, part, offset, cert):
    if type(offset) is not int or offset < 0 or offset % CHUNK or offset >= part["size"]:
        raise ValueError("组件偏移量无效")
    with (TRUST / "native" / part["sha256"]).open("rb") as f:
        f.seek(offset)
        data = f.read(min(CHUNK,part["size"]-offset))
        if len(data) != min(CHUNK,part["size"]-offset):
            raise ValueError("组件不完整")
    return pack(TRUST,cert,dict(device=job.device,order=job.id,seq=job.seq,component=part["sha256"],
                                offset=offset,digest=hashlib.sha256(data).hexdigest(),
                                data=base64.b64encode(data).decode()))


def bundle(job, packet, parts, cert):
    yield b"TP47" + struct.pack(">I",len(packet)) + packet
    for desc in parts:
        for offset in range(0,desc["size"],CHUNK):
            blob = segment(job,desc,offset,cert)
            yield struct.pack(">I",len(blob)) + blob


def attach_fleet(bp, project_for):
    enrollment.attach_enrollment(bp, TRUST, serial)
    def scope_for(pid, write=False):
        if not current_app.config.get("EDGE_P6_PREVIEW"):
            raise Forbidden("实机管理未开放")
        resource_hub.enabled(write)
        return account.account_info(project_for(pid, write).org, pid, project_for, write)

    @bp.route("/<int:pid>/fleet/products", methods=["GET","POST"])
    @permission_required("ai:edge:list")
    def products(pid):
        scope=scope_for(pid,request.method=="POST")
        if not current_user().is_admin:
            raise Forbidden("仅平台管理员可维护标准目录")
        if request.method=="POST":
            with serial():
                return jsonify(code=0,data=publications.release_native(request.get_json(),scope["Actor"]))
        return jsonify(code=0,data=[dict(name=m["name"],engine=m["engine"],id=m["app"],
            version=m["version"],models=m["models"],confidence=m["fields"]["Confidence"]["Default"],
            targets=m.get("targets"),
            size=sum(c["size"] for c in m["components"])) for m in publications.product_versions()])

    @bp.post("/<int:pid>/fleet/claim-preview")
    @permission_required("ai:edge:list")
    def claim_preview(pid):
        scope_for(pid, True)
        access("bind")
        if not request.content_length or request.content_length > 32768:
            raise ValueError("申请大小无效")
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError("请选择有效的离线申请")
        return jsonify(code=0, data=enrollment.inspect_application(
            TRUST, body.get("device"), body.get("application")))

    @bp.route("/<int:pid>/fleet", methods=["GET", "POST"])
    @permission_required("ai:edge:list")
    def fleet(pid):
        write = request.method == "POST"
        scope = scope_for(pid, write)
        if write:
            if not request.content_length or request.content_length > 32768:
                raise ValueError("请求大小无效")
            with serial():
                body=request.get_json()
                if isinstance(body,dict) and body.get("op")=="move":
                    dest=scope_for(account.integer(body.get("destination"),1),True)
                    if dest["Org"]!=scope["Org"]:
                        raise Forbidden("只能在同一客户内迁移")
                return jsonify(code=0, data=submit(scope,body))
        records = FleetNode.query.filter_by(project=pid, org=scope["Org"]).all()
        jobs = FleetJob.query.filter_by(project=pid).order_by(FleetJob.created.desc(), FleetJob.seq.desc())
        pending = jobs.filter(FleetJob.state.in_(["offline","preparing","queued","sent"])).all()
        recent = jobs.filter(FleetJob.state.in_(["failed","done","cancelled"])).limit(128).all()
        # Include the user's exact draft orders even after they leave the recent page.
        requested = set(request.args.get("requests", "").split(",")) - {""}
        if len(requested) > 66 or any(not KEY.fullmatch(k) for k in requested):
            raise ValueError("待核对订单编号无效")
        missing = requested - {j.id for j in pending + recent}
        if missing:
            recent.extend(jobs.filter(FleetJob.id.in_(missing), FleetJob.author == scope["Actor"]).all())
        # A billing link is an explicit project-authorized read, even for a removed
        # device or an older order by a different project member. Never auto-resume it.
        original = request.args.get("order")
        if original and KEY.fullmatch(original) and not any(j.id == original for j in pending + recent):
            recent.extend(jobs.filter(FleetJob.id == original).all())
        reservations = {}
        relevant = [j for j in pending if j.op in DELIVER | {"bind", "unbind"}]
        if relevant:
            try:
                state = account.call(dict(scope, Action="state"))
                installed = {b["ID"]: b for b in state["Boxes"] if b["Project"] == pid}
                for job in relevant:
                    reservations[job.id] = billing.reservation_for(
                        job, scope["Org"], installed.get(job.device), state.get("Refs"))
            except (OSError, account.Conflict):
                # Preserve the order and its actions even if the ledger is temporarily unavailable.
                pass
        nodes = {}
        for n in records:
            status = {k:v for k,v in n.status.items() if not k.startswith("_")}
            status["workload"] = running_breakdown(status) if now()-n.seen<25 else {}
            status.pop("sources", None)
            status["needsMaintenanceApproval"] = requires_site_window(n)
            health = status.get("v5Health")
            if isinstance(health,dict):
                permit = health.get("approval")
                public_approval = ({k:permit[k] for k in ("version","until") if k in permit}
                                   if isinstance(permit,dict) else {})
                status["v5Health"] = dict(health,approval=public_approval)
            if not current_user().is_admin or now() - n.seen > 12 or not has_perm(current_user(), "ai:edge:operate"):
                status.pop("preview", None)
            claim=db.session.get(DeviceClaim,n.id)
            if (not has_perm(current_user(), "ai:edge:operate") or (claim and claim.frozen)
                    or now()-n.seen >= 25):
                status.pop("events", None)
            if not (has_perm(current_user(),"ai:edge:manage") or has_perm(current_user(),"ai:edge:deliver")):
                status.pop("impact",None)
            if "events" in status:
                status["events"] = approved_events(status, status["events"])
            nodes[n.id] = dict(frozen=bool(claim and claim.frozen),status=status, localRevision=n.status.get("_local",0), seq=n.seq, seen=n.seen, online=now()-n.seen < 25, pending=n.pending)
        return jsonify(code=0, data=dict(hardwareOnly=bool(current_app.config.get('EDGE_HARDWARE_ONLY')),nodes=nodes, jobs=[dict(public(j), reservation=reservations.get(j.id)) for j in pending+recent],
                                         admin=current_user().is_admin, review=has_perm(current_user(), "ai:training:edit")))

    @bp.post("/<int:pid>/fleet/quote")
    @permission_required("ai:edge:list")
    def fleet_quote(pid):
        scope=scope_for(pid,True)
        access("deploy")
        body=request.get_json()
        targets=body.get("targets",[])
        if not isinstance(targets,list) or not 1<=len(targets)<=64:
            raise ValueError("请选择 1 至 64 台设备")
        with serial():
            rows=[]
            notes={}
            text(body,"app")
            for target in targets:
                device=text(target,"device")
                peer(device,pid,scope["Org"])
                node=db.session.get(FleetNode,device)
                claim=db.session.get(DeviceClaim,device)
                if not node or node.pending or (claim and claim.frozen):
                    notes[device]="设备未就绪、已冻结或有在途订单"
                elif body["app"].startswith("p5-native-") and (reason := native_incompatibility(body["app"], node, claim)):
                    notes[device]=reason
                elif running_breakdown(node.status).get(body.get("app"),{}).get("queued"):
                    notes[device]="请在盒端完成或取消排队中的视频作业"
                else:
                    rows.append(dict(Device=device,Streams=account.integer(target.get("streams"),1,16)))
            if not rows:
                raise ValueError("；".join(dict.fromkeys(notes.values())))
            state=account.call(dict(scope,Action="state"))
            data,_=prepare(dict(op="deploy",App=dict(ID=body.get("app"),Version=body.get("version"),Streams=1)),
                           scope,state,rows[0]["Device"],os.urandom(16).hex())
            if len({r["Device"] for r in rows})!=len(rows):
                raise ValueError("请勿重复选择同一台设备")
            # Exclude incompatible units before quoting the shared quota, even for
            # re-granted offers whose ID no longer describes the underlying runtime.
            for r in rows:
                device = r["Device"]
                reason = runtime_issue(data["App"], db.session.get(FleetNode,device), db.session.get(DeviceClaim,device))
                if reason:
                    notes[device] = reason
            rows = [r for r in rows if r["Device"] not in notes]
            if not rows:
                raise ValueError("；".join(dict.fromkeys(notes.values())))
            data.update(Device=rows[0]["Device"], Hardware=rows[0]["Device"])
            due = account.integer(body.get("due", 0), 0, now() + 86400 * 30)
            validate_schedule(due, now())
            if due and (body.get("offline") or due >= state["Until"] or
                        due >= data["App"].get("Policy", {}).get("Expires", 2**53)):
                raise ValueError("预约须为在线交付，且在套餐和应用授权到期前")
            size = download_size(data["App"])
            data.update(Action="hardwareQuote",Targets=rows)
            quote=account.call(data)
            quote["Digest"] = data["App"]["Contract"]["Digest"]
            quote["Capabilities"] = caps.describe(data["App"])
            if data["App"]["Contract"]["Runtime"] == caps.TARGETS:
                quote["TargetPolicy"] = publications.native_checked(data["App"])["targets"]
            quote["Rows"].extend(dict(Device=k,Accepted=False,Reason=v) for k,v in notes.items())
            for r in quote["Rows"]:
                node=db.session.get(FleetNode,r["Device"])
                r["Online"]=bool(node and now()-node.seen<25)
                r["Version"]=node.status.get("version","未知") if node else ""
                b=next((b for b in state["Boxes"] if b["ID"]==r["Device"]),{})
                r["Tasks"]=[t["Name"] for t in b.get("Tasks",{}).values()
                            if t["Running"] and body["app"] in t["Settings"]]
                r["Capacity"]=b.get("Capacity",0)
                r["Resources"] = resource_snapshot(node, body["app"], size)
                r["LocalRevision"] = node.status.get("_local",0) if node else 0
                r["Seq"] = node.seq if node else 0
                r["Impact"] = [i for i in node.status.get("impact",[]) if body["app"] in i["apps"]] if node and "impact" in node.status else None
                r["CurrentVersion"] = b.get("Apps",{}).get(body["app"],{}).get("Version")
            return jsonify(code=0,data=quote)

    @bp.post("/<int:pid>/fleet/exception")
    @permission_required("ai:edge:list")
    def fleet_exception(pid):
        scope=scope_for(pid,True)
        user=current_user()
        body=request.get_json()
        op=text(body,"op")
        device=text(body,"device")
        with serial():
            peer(device,pid,scope["Org"])
            n=FleetNode.query.filter_by(id=device,org=scope["Org"],project=pid).first_or_404()
            if op in ("freeze","recover"):
                access("group")
                if op=="recover" and not user.is_admin:
                    raise Forbidden("解冻需平台管理员人工核实")
                claim=db.session.get(DeviceClaim,device)
                if claim is None:
                    claim=DeviceClaim(id=device,org=n.org,project=pid,seq=n.seq,expiry=0)
                    db.session.add(claim)
                claim.frozen=op=="freeze"
                note=text(body,"note")
            elif op in ("cancel","reschedule"):
                job=FleetJob.query.filter_by(id=text(body,"id"),project=pid,device=device).first_or_404()
                access(job.op, reconcile=op == "cancel")
                legacy_prepare = op=="cancel" and job.state=="preparing" and job.op in SITE_ONLY | MAINTENANCE
                if n.pending!=job.id or not (job.state=="queued" or legacy_prepare):
                    raise ValueError("只允许修改设备尚未领取的在线订单")
                if op=="reschedule":
                    if job.op!="deploy":
                        raise ValueError("只支持调整应用下发时间")
                    job.due=account.integer(body.get("due"),now()+1,min(now()+2592000,job.detail["extra"]["until"]-1))
                    note="改期至 "+str(job.due)
                else:
                    # A released order never left the server. The next order reuses its device sequence.
                    cancel_unclaimed(scope, job)
                    n.pending=None
                    job.state="cancelled"
                    note=job.reason="领取前取消"
            else:
                raise ValueError("处理方式无效")
            db.session.add(Activity(project=pid,author=user.id,action="设备处理 · "+op,
                                    info=dict(device=device,reason=note,order=body.get("id"))))
            db.session.commit()
            if op=="cancel":
                (folder()/job.id).unlink(missing_ok=True)
            return jsonify(code=0,data=True)

    @bp.get("/<int:pid>/fleet/<device>/history")
    @permission_required("ai:edge:operate")
    def fleet_history(pid,device):
        scope=scope_for(pid)
        peer(device,pid,scope["Org"])
        node=FleetNode.query.filter_by(id=device,org=scope["Org"],project=pid).first_or_404()
        claim=db.session.get(DeviceClaim,device)
        if not node.seen or now()-node.seen>=25 or claim and claim.frozen:
            return jsonify(code=0,data=[])
        rows=ControlRecord.query.filter_by(org=scope["Org"],project=pid,kind="events",subject=device).first()
        items=rows.data.get("events",[]) if rows else []
        return jsonify(code=0,data=approved_events(node.status,items))

    @bp.post("/<int:pid>/fleet/<rid>/retry")
    @permission_required("ai:edge:list")
    def retry_fleet(pid, rid):
        scope = scope_for(pid, True)
        with serial():
            job = FleetJob.query.filter_by(id=rid, project=pid).first_or_404()
            access(job.op)
            cert = peer(job.device, pid, scope["Org"])[0]
            node = db.session.get(FleetNode, job.device)
            if node.pending != job.id or job.state != "preparing":
                raise ValueError("此订单无需重试")
            resume(node, job, cert)
            return jsonify(code=0, data=public(job))

    @bp.route("/<int:pid>/fleet/<rid>/file", methods=["GET", "POST"])
    @permission_required("ai:edge:list")
    def fleet_file(pid, rid):
        scope = scope_for(pid, True)
        job = FleetJob.query.filter_by(id=rid, project=pid).first_or_404()
        access(job.op, reconcile=request.method == "POST")
        cert = peer(job.device, pid, scope["Org"])[0]
        with serial():
            node = db.session.get(FleetNode, job.device)
            if request.method == "GET":
                if job.state == "preparing":
                    resume(node, job, cert)
                if job.state != "offline":
                    raise ValueError("该文件不可导出")
                packet = (folder()/rid).read_bytes()
                parts = components(job)
                if parts and all((TRUST / "native" / d["sha256"]).is_file() for d in parts):
                    from flask import stream_with_context
                    packet = stream_with_context(bundle(job,packet,parts,cert))
                return Response(packet, mimetype="application/octet-stream",
                                headers={"Cache-Control":"no-store"})
            receipt = message(cert, job.device).get("receipt") or {}
            if receipt.get("id") != rid or not (job.detail["offline"] or (job.op in SITE_ONLY and job.state=="sent")):
                raise ValueError("回执与离线订单不匹配")
            repeated = job.state in ("done","failed")
            if job.state in ("offline","sent") and node.pending == rid:
                settle(node, job, receipt, {})
            return jsonify(code=0, data=dict(public(job), repeated=repeated))

    @bp.post("/<int:pid>/fleet/sample")
    @permission_required("ai:training:edit")
    def fleet_sample(pid):
        from io import BytesIO
        from PIL import Image, ImageFilter
        from models.project import Activity
        from models.training import TrainingDataset
        from services import asset_access

        scope = scope_for(pid, True)
        access("watch")
        body = request.get_json()
        device = text(body, "device")
        peer(device, pid, scope["Org"])
        node = FleetNode.query.filter_by(id=device, project=pid, org=scope["Org"]).first_or_404()
        if node.status.get("v5Health") is not None:
            raise ValueError("升级后的盒子请在事件中心审核现场授权的脱敏样本")
        archive=ControlRecord.query.filter_by(org=scope["Org"],project=pid,kind="events",subject=device).first()
        events=node.status.get("events",[])+(archive.data.get("events",[]) if archive else [])
        event = next((e for e in events if
                      all(body.get(k) == e.get(k) for k in ("task","app","time"))), None)
        if not event or event["time"] < now()-86400:
            raise ValueError("此告警已超出保留时间，请刷新")
        check_sample_permission(node, event)
        with Image.open(BytesIO(base64.b64decode(event["image"], validate=True))) as im:
            if im.format != "JPEG" or max(im.size)>640:
                raise ValueError("图片格式异常")
            output = BytesIO()
            im.convert("RGB").filter(ImageFilter.GaussianBlur(8)).save(output, "JPEG", quality=85)
        data = output.getvalue()
        digest = hashlib.sha256(data).hexdigest()
        if not body.get("approved"):
            return jsonify(code=0, data=dict(digest=digest, image=base64.b64encode(data).decode()))
        if body["approved"] != digest:
            raise ValueError("样本已发生变化，请重新复核")
        did = account.integer(body.get("draft"),1)
        ds = db.session.get(TrainingDataset, did)
        if not ds or ds.status!="draft" or ds.work_org!=scope["Org"]:
            raise Forbidden("只能写入当前组织的派生草稿")
        asset_access.require_owner(ds)
        target = Path(current_app.config["UPLOAD_FOLDER"])/"datasets"/str(did)
        if not (target/".parent.json").is_file() or not (target/".project").is_file() or (target/".project").read_text()!=str(pid):
            raise Forbidden("草稿与当前项目不匹配")
        path = target/"raw"/"images"/("review_"+digest+".jpg")
        with serial():
            check_sample_permission(FleetNode.query.filter_by(id=device, project=pid, org=scope["Org"]).first(),event)
            if path.exists():
                raise ValueError("此样本已回流到该草稿")
            builds.admit(scope["Org"], scope["Actor"], len(data))
            row = Activity(project=pid,author=scope["Actor"],action="现场脱敏样本已复核",
                           info=dict(device=device,task=event["task"],app=event["app"],time=event["time"],
                                     file=path.name,datasetId=did,digest=digest))
            with path.open("xb") as f:
                f.write(data)
            try:
                db.session.add(row)
                db.session.commit()
            except Exception:
                path.unlink(missing_ok=True)
                raise
        return jsonify(code=0, data=dict(id=row.id))


    @bp.post("/relay/<device>")
    def hardware_relay(device):
        cfg = current_app.config
        if not (cfg.get("EDGE_P6_PREVIEW") and cfg.get("EDGE_PREVIEW_WRITES") and cfg.get("EDGE_V4_PREVIEW")):
            raise Forbidden()
        cert, org, pid = peer(device)
        msg = message(cert, device)
        nonce = msg.get("nonce")
        if not isinstance(nonce, str) or not KEY.fullmatch(nonce) or abs(now()-int(msg.get("time",0))) > 90:
            raise ValueError("设备请求无效或时间不同步")
        if "component" in msg:
            job = db.session.get(FleetJob, msg.get("order"))
            node = db.session.get(FleetNode,device)
            claim = db.session.get(DeviceClaim,device)
            if (not job or not node or node.pending!=job.id or job.device!=device or
                    job.state!="sent" or job.project!=pid or node.org!=org or
                    job.seq!=msg.get("seq") or (claim and claim.frozen) or
                    job.detail["extra"].get("until",0)<now()):
                raise Forbidden("组件订单无效")
            desc = next((d for d in components(job) if d["sha256"]==msg["component"]),None)
            if not desc or not (TRUST/"native"/desc["sha256"]).is_file():
                raise ValueError("云端缺少对应的原厂模型组件")
            return Response(segment(job,desc,msg.get("offset"),cert),mimetype="application/octet-stream",
                            headers={"Cache-Control":"no-store"})
        status = msg.get("status")
        if not isinstance(status, dict) or not isinstance(status.get("mediaConsent",{}),dict):
            raise ValueError("遥测数据无效")
        reply = dict(nonce=nonce)
        sync=status.pop('v5Sync',None)
        with serial():
            node = db.session.get(FleetNode, device)
            if node and (node.org, node.project) == (org, pid):
                recent = node.status.get("_seen", [])
                if nonce in recent or msg["time"] < node.status.get("_stamp", 0):
                    raise ValueError("过期心跳")
                node.seen = now()
                local = node.status.get("_local", 0)
                claim = db.session.get(DeviceClaim,device)
                job = db.session.get(FleetJob, node.pending) if node.pending else None
                changing = bool(job and job.op in ("bind", "move", "unbind"))
                latest = assignment(node)
                old = binding_record(node)
                binding = sync.get("binding") if isinstance(sync,dict) else None
                fresh = bool(latest and not changing and msg.get("seq")==node.seq and not (claim and claim.frozen))
                sync_allowed = fresh and binding_matches(node,latest,binding,old)
                # No V5 credentials are necessary for a legacy V4 binding. Once a
                # V5 binding is known, missing or mismatched credentials fail closed.
                media_allowed = fresh and (sync_allowed or (sync is None and not old and latest.op=="bind"))
                status["events"] = approved_events(status,status.get("events") or [])[:5] if media_allowed else []
                if latest and latest.op=="move" and status["events"]:
                    boundary=latest.detail.get("assignedAt",latest.created)
                    status["events"]=[e for e in status["events"] if e["time"]>boundary]
                if not media_allowed:
                    status.pop("mediaConsent", None)
                if (status.get("mediaConsent") or {}).get("preview") is not True:
                    status.pop("preview", None)
                node.status = dict(status, _local=local, _seen=[nonce]+recent[:96], _stamp=msg["time"],
                                   _v5Maintenance=requires_site_window(node,claim) or "v5Health" in status)
                if sync_allowed:
                    from services import v5_events, v5_hooks
                    v5_hooks.start()
                    boundary=latest.detail.get("assignedAt",latest.created) if latest.op=="move" else None
                    ack=v5_events.accept(node,sync,now(),not_before=boundary,snapshot=msg.get("local"))
                    if ack:
                        reply['v5Sync']=ack
                        if not old:
                            old=ControlRecord(org=org,project=pid,kind='v5binding',subject=device,actor=0)
                            db.session.add(old)
                        old.data=dict(order=latest.id,binding=binding)
                if status.get("events"):
                    archive=ControlRecord.query.filter_by(org=org,project=pid,kind="events",subject=device).first()
                    if not archive:
                        archive=ControlRecord(org=org,project=pid,kind="events",subject=device,actor=0,data={})
                        db.session.add(archive)
                    prior = archive.data.get("events",[]) if archive.data.get("binding")==binding else []
                    unique={(e["task"],e["app"],e["time"],e.get("eventId")):e for e in
                            status["events"]+approved_events(status,prior)}
                    archive.data={"binding":binding,"events":sorted(unique.values(),key=lambda e:-e["time"])[:100]}
                if job and not msg.get("keepalive") and not job.detail["offline"] and job.due<=now() and not (claim and claim.frozen and job.state=="queued"):
                    if job.state in ("queued", "sent"):
                        settle(node, job, msg.get("receipt"), status)
                    if job.state in ("queued", "sent") and job.op not in SITE_ONLY:
                        try:
                            # Check the latest signed heartbeat before every send,
                            # including previously queued and rescheduled commands.
                            check_maintenance_order(node,job)
                        except ValueError as exc:
                            job.reason = str(exc)[:150]
                        else:
                            job.reason = ""
                            job.state = "sent"
                            reply["packet"] = base64.b64encode((folder()/job.id).read_bytes()).decode()
                snapshot = msg.get("local")
                if not changing and not node.pending and snapshot and snapshot["revision"] > local and msg.get("seq") == node.seq:
                    actor = FleetJob.query.filter_by(device=device, state="done").order_by(FleetJob.seq.desc()).first()
                    if actor:
                        scope = dict(Org=org, Project=pid, Actor=actor.author)
                        revision = account.call(dict(scope, Action="state"))["Revision"]
                        account.call(dict(scope, Action="localSync", Request=os.urandom(16).hex(),
                                          Revision=revision, Hardware=device, Device=device,
                                          LocalTasks=snapshot["tasks"], LocalCameras=snapshot["cameras"]))
                        node.status = dict(node.status, _local=snapshot["revision"])
                db.session.commit()
        return Response(pack(TRUST, cert, reply), mimetype="application/octet-stream",
                        headers={"Cache-Control":"no-store"})
