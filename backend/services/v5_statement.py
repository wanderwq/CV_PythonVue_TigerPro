"""Read-only commercial statements from the licensed ledger; no synthetic history."""
import csv
import io
from datetime import datetime, timedelta, timezone
from collections import Counter
import os
from pathlib import Path
import secrets
import threading
import time

from sqlalchemy.exc import IntegrityError


from extensions import db
from models.project import ControlRecord, Project, FleetJob
from security import current_user
from services import account_preview
from services.edge_preview import Conflict, EdgeRequest
from services.v5_contracts import insert, ledger, records, METRICS, freeze

CST = timezone(timedelta(hours=8))
ALLOCATIONS = ("Devices", "Streams", "Models")
LABELS = ("训练时长（卡时）", "存储（GB）", "设备（台）", "应用（路）", "模型（个）")
ACTIONS = {"issue": "发码", "voidCode": "作废", "activate": "激活", "hardwareOK": "成功回执",
           "hardwareFail": "拒绝或撤销", "deploy": "下发", "bind": "绑定", "unbind": "解绑",
           "uninstall": "卸载", "rollback": "回退", "move": "转移", "localSync": "本地同步"}


def sync(org, reader=ledger):
    """Append validated journal pages to a disposable query projection, never to balances."""
    q = records(org, "v5_entry")
    latest = q.order_by(ControlRecord.subject.desc()).first()
    cursor = latest.data["Revision"] if latest else 0
    page = reader(org, "journal", Revision=cursor)
    opening = page["Opening"]
    target = page["Revision"]
    if not latest:
        cursor = opening["Revision"]
        insert(org, "v5_entry", f"{cursor:020d}", opening, 0)
        balance = opening["After"]
    else:
        first = q.order_by(ControlRecord.subject.asc()).first()
        if first.data != opening:
            raise Conflict("授权账本期初与本地记录不一致，请核对备份")
        balance = latest.data["After"]
    while True:
        for e in page["Rows"]:
            if e["Revision"] > target:
                break
            if e["Revision"] != cursor + 1 or e["Before"] != balance:
                raise Conflict("授权流水不连续，请核对原账本")
            cursor, balance = e["Revision"], e["After"]
            insert(org, "v5_entry", f"{cursor:020d}", e, e["Actor"])
        if cursor == target:
            break
        if not page["Rows"] or cursor > target:
            raise Conflict("账本修订不连续，请检查账本版本")
        page = reader(org, "journal", Revision=cursor)
    if page["Revision"] != target or page["Current"] != balance:
        raise Conflict("账户已变化或余额不一致，请重新核对")
    db.session.commit()
    return opening, balance, target


def period(month):
    try:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=CST)
        end = (start + timedelta(days=32)).replace(day=1)
        if start.strftime("%Y-%m") != month or start > datetime.now(CST):
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise ValueError("请选择有效账期") from None
    return int(start.timestamp()), int(end.timestamp())


def summary(before, after, changes, current=None):
    result = []
    for m, label in zip(METRICS, LABELS):
        opening, closing = before["Limits"][m], after["Limits"][m]
        used = after["Used"].get(m)
        if used is None and current is not None:
            used = round(current[m], 6)
        held = after["Reserved"].get(m, 0)
        free = None if used is None else (-1 if closing < 0 else max(0, round(closing - used - held, 6)))
        result.append(dict(metric=m, name=label, opening=opening, closing=closing,
                           initialUsed=before["Used"].get(m), initialHeld=before["Reserved"].get(m),
                           added=changes[m]["added"], taken=changes[m].get("taken"),
                           released=changes[m].get("released"), used=used, held=held if m in ALLOCATIONS else None,
                           free=free))
    return result


def statement(org, month, offset=0, export=False):
    start, end = period(month)
    opening, balance, revision = sync(org)
    now = int(datetime.now(CST).timestamp())
    if opening.get("Incomplete", False) and end <= opening["Time"]:
        raise Conflict("本账期早于可核实的期初，无法生成完整账单")
    incomplete = opening.get("Incomplete", False) and start < opening["Time"]
    q = records(org, "v5_entry").filter(ControlRecord.subject <= f"{revision:020d}")
    stamp = ControlRecord.data["Time"].as_integer()
    previous = q.filter(stamp < start).order_by(ControlRecord.subject.desc()).first()
    before = previous.data["After"] if previous else opening["After"]
    after = before
    changes = {m: dict(added=0, **(dict(taken=0, released=0) if m in ALLOCATIONS else {}))
               for m in METRICS}
    contracts = {r.data.get("issue"): r.subject for r in records(org, "v5_contract") if r.data.get("issue")}
    for log in records(org, "v5_contract_log"):
        if log.data["action"] == "发码成功":
            contracts[log.data["request"]] = log.data["key"]
    actor = current_user()
    visible = {p.id for p in Project.query.filter_by(org=org)
               if actor.is_admin or actor.id == p.owner or actor.id in (p.members or [])}
    rows, problems, count = [], [], 0
    events = q.filter(stamp >= start, stamp < end).order_by(ControlRecord.subject.asc())
    for entry in events:
        e = entry.data
        if e["Action"] == "opening":
            continue
        prev, after = e["Before"], e["After"]
        if prev != (before if count == 0 else last):
            raise Conflict("流水时序异常，请检查原始账本时间")
        last = after
        if e["Action"] == "activate":
            for key in METRICS:
                amount = e["Added"][key]
                item = changes[key]
                item["added"] = -1 if amount < 0 or item["added"] < 0 else item["added"] + amount
        delta = {}
        for key in ALLOCATIONS:
            diff = after["Used"][key] - prev["Used"][key]
            delta[key] = diff
            changes[key]["taken"] += max(diff, 0)
            changes[key]["released"] += max(-diff, 0)
        hidden = bool(e["Project"] and e["Project"] not in visible)
        receipt = ""
        if not hidden and e["Action"] in ("hardwareOK", "hardwareFail"):
            job = db.session.get(FleetJob, e.get("Order"))
            if job and job.project == e["Project"] and job.device == e.get("Device"):
                receipt = job.state
            matches = ("done",) if e["Action"] == "hardwareOK" else ("failed", "cancelled")
            if receipt not in matches:
                problems.append(dict(revision=e["Revision"], reason="订单与回执状态待核对"))
        if export or offset <= count < offset + 100:
            op = e.get("Operation", "")
            details = dict(revision=e["Revision"], timestamp=e["Time"],
                           action=ACTIONS.get(e["Action"], e["Action"]), operation=ACTIONS.get(op, op),
                           contract=contracts.get(e.get("Issue"), ""), delta=delta, reserved=after["Reserved"],
                           added=e.get("Added") if e["Action"] == "activate" else None,
                           months=e.get("Months") if e["Action"] == "activate" else None,
                           until=after["Until"], restricted=hidden)
            if not hidden:
                details.update(order=e.get("Order") or e["Request"], actor=e["Actor"], project=e["Project"],
                               device=e.get("Device", ""), app=e.get("Application", ""),
                               version=e.get("Version", ""), receipt=receipt)
            rows.append(details)
        count += 1
    current = account_preview.usage(org) if start <= now < end else None
    if current is not None and after != balance:
        raise Conflict("账期余额与实时余额不一致，请核实系统时间")
    return dict(month=month, org=org, revision=revision, incomplete=incomplete, since=opening["Time"],
                items=summary(before, after, changes, current), problems=problems, rows=rows, count=count,
                trained=current["Trained"] if current is not None else None, until=after["Until"])


def printable(value):
    if value is None:
        return ""
    if isinstance(value, str):
        value = value.replace("\n", " ").replace("\r", " ")
        if value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def csv_report(data):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)

    def write(*values):
        writer.writerow([printable(x) for x in values])

    def stamp(t):
        return datetime.fromtimestamp(t, CST).strftime("%Y-%m-%d %H:%M:%S") if t else ""

    def quota(n):
        return "无限制" if n == -1 else n

    write("客户编号", data["org"], "账期", data["month"], "账本修订", data["revision"],
          "统一到期", stamp(data["until"]), "历史", "期初前不完整" if data["incomplete"] else "完整")
    write("训练为累计卡时，存储为当前占用，历史读数缺失时留空；模型训练数仅统计。时间为北京时间。")
    write("额度", "期初总额", "期初占用", "期初预留", "新增额度", "新增占用", "释放", "期末总额", "已用", "预留", "剩余")
    for r in data["items"]:
        write(*(quota(r[k]) for k in ("name", "opening", "initialUsed", "initialHeld", "added", "taken",
                                       "released", "closing", "used", "held", "free")))
    for p in data["problems"]:
        write("待核对", p["revision"], p["reason"])
    write("修订", "时间", "事件", "业务", "合同", "经办人", "项目", "设备", "应用", "版本", "订单", "回执",
          "占用变化（设备/路/模型）", "变化后预留（设备/路/模型）", "新增额度（卡时/GB/台/路/模型）", "延期月", "统一到期")
    for e in data["rows"]:
        write(e["revision"], stamp(e["timestamp"]), e["action"], e["operation"], e["contract"],
              e.get("actor"), "其他项目" if e["restricted"] else e.get("project"), e.get("device"),
              e.get("app"), e.get("version"), e.get("order"), e.get("receipt"),
              "/".join(str(e["delta"][x]) for x in ALLOCATIONS),
              "/".join(str(e["reserved"][x]) for x in ALLOCATIONS),
              "/".join(str(quota(e["added"][x])) for x in METRICS) if e["added"] else "",
              e["months"], stamp(e["until"]))
    return stream.getvalue().encode("utf-8-sig")


def observe(org, action, **kwargs):
    # Internal observer is reserved for reads. Never impersonate a customer or admin.
    if action not in {"journal", "state"}:
        raise ValueError("只允许读取授权账本")
    return account_preview.call(dict(Actor=2**31 - 1, Org=org, Project=0, Action=action) | kwargs)


def reconcile(org, day=None):
    """Reconcile a single revision. A changing ledger must never trigger an automatic freeze."""
    manual = day is None
    subject = ("manual-" + secrets.token_hex(16)) if manual else day
    prior = records(org, "v5_reconcile").filter_by(subject=subject).first()
    if prior:
        return prior.data
    _, balance, revision = sync(org, observe)

    def state(pid=0):
        s = observe(org, "state", Project=pid)
        if s["Revision"] != revision:
            raise Conflict("核对期间授权发生变化，请稍后重试")
        return s

    snapshot = state()
    issues = Counter()
    if any(snapshot[key] != balance[key] for key in ("Limits", "Used", "Reserved", "Until")):
        issues["余额与授权流水不符"] += 1
    projects = {pid for (pid,) in db.session.query(Project.id).filter_by(org=org)}
    devices, streams, model_refs = set(), 0, Counter()
    for pid in projects:
        for box in state(pid)["Boxes"]:
            if box["Project"] != pid or box["ID"] in devices:
                issues["设备归属或安装记录异常"] += 1
                continue
            devices.add(box["ID"])
            for app in (box.get("Apps") or {}).values():
                streams += app["Streams"]
                model_refs.update(app["Models"])
    if (balance["Used"] != dict(Devices=len(devices), Streams=streams, Models=len(model_refs))
            or dict(model_refs) != (snapshot.get("Refs") or {})):
        issues["安装引用与设备、路数或模型占用不符"] += 1

    events = records(org, "v5_entry").filter(ControlRecord.subject <= f"{revision:020d}")
    receipt_ids = set()
    for row in events.filter(ControlRecord.data["Action"].as_string().in_(["hardwareOK", "hardwareFail"])):
        e = row.data
        job = db.session.get(FleetJob, e["Order"])
        receipt_ids.add(e["Order"])
        allowed = {"done"} if e["Action"] == "hardwareOK" else {"failed", "cancelled"}
        if (not job or job.project != e["Project"] or job.project not in projects
                or job.device != e["Device"] or job.state not in allowed):
            issues["设备回执与订单状态不符"] += 1
    if projects:
        for row in events.filter(ControlRecord.data["Action"].as_string().in_(["bind", "deploy", "unbind", "uninstall"])):
            e = row.data
            if e["Request"] not in receipt_ids and e["Project"] in projects:
                job = db.session.get(FleetJob, e["Request"])
                if not job or job.project != e["Project"] or job.state not in {"preparing", "queued", "sent", "offline"}:
                    issues["订单缺少匹配的预留或回执"] += 1

    vouchers = {x["Request"]: x for x in snapshot["Codes"] if x.get("Request")}
    affected = []
    for row in records(org, "v5_contract"):
        d = row.data
        if d["status"] in ("issuing", "voiding"):
            issues["发码或作废等待经办人确认"] += 1
            continue
        if d["status"] != "issued":
            continue
        v = vouchers.get(d["issue"])
        if not v or v.get("Limits") != d["Limits"] or v.get("Months") != d["Months"] or v["Suffix"] != d["suffix"]:
            issues["合同权益与账本授权码不符"] += 1
            if not d.get("frozen"):
                affected.append(row)
    state()
    for row in affected:
        freeze(row, row.data["version"], "自动核对发现合同权益与账本授权码不符", 0, revision)
    result = dict(at=int(time.time()), revision=revision, issues=dict(issues), manual=manual)
    insert(org, "v5_reconcile", subject, result, current_user().id if manual else 0)
    db.session.commit()
    return result


def daily():
    """Local-process and cross-worker coordination on the same instance volume as SQLite."""
    import fcntl
    from flask import current_app
    from services.organization_auth import active_org

    root = Path(current_app.instance_path)
    root.mkdir(parents=True, exist_ok=True)
    day = datetime.now(CST).date().isoformat()
    success = True
    with (root / "v5-reconcile.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        customers = {org for (org,) in db.session.query(ControlRecord.org).filter(
            ControlRecord.kind.in_(["v5_client", "v5_entry", "v5_contract"])).distinct()}
        customers.update(org for (org,) in db.session.query(EdgeRequest.org).distinct())
        customers.update(org for (org,) in db.session.query(Project.org).filter(Project.org.isnot(None)).distinct())
        for org in sorted(customers):
            try:
                if org and active_org(org):
                    reconcile(org, day)
            except IntegrityError:
                db.session.rollback()
                if not records(org, "v5_reconcile").filter_by(subject=day).first():
                    success = False
                    current_app.logger.warning("合同对账并发冲突，稍后重试，客户 %s", org)
            except Exception as exc:
                db.session.rollback()
                success = False
                # Do not log raw exceptions containing SQL parameters or account data.
                current_app.logger.warning("合同对账延后，客户 %s，错误类型 %s", org, type(exc).__name__)
            finally:
                db.session.remove()
    return success


_worker_lock = threading.Lock()


def start_worker(app):
    if (app.testing or not app.config.get("EDGE_V4_PREVIEW") or not app.config.get("EDGE_PREVIEW_WRITES")
            or not app.config.get("EDGE_HARDWARE_ONLY")):
        return

    def loop():
        while True:
            ok = False
            try:
                with app.app_context():
                    ok = daily()
            except Exception as exc:
                app.logger.warning("每日合同对账暂不可用，错误类型 %s", type(exc).__name__)
            time.sleep(86400 if ok else 900)

    with _worker_lock:
        previous = app.extensions.get("v5_contract_worker")
        if previous and previous[0] == os.getpid() and previous[1].is_alive():
            return
        thread = threading.Thread(target=loop, daemon=True, name="v5-contract-reconciliation")
        thread.start()
        app.extensions["v5_contract_worker"] = (os.getpid(), thread)
