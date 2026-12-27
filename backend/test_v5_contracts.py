"""Contract API with real JWT, scoped identities, SQLite and deterministic ledger stub."""
import copy
import importlib.util
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Blueprint, Flask, g
from flask_jwt_extended import create_access_token

from extensions import db, jwt
from models import User
from models.project import ControlRecord, Project, FleetJob
import security
from services import v5_contracts as sales, v5_statement, account_preview, tenant_scope
from services.edge_preview import Conflict

BASE = "/api/v5/contracts"
LIMITS = {"Streams": 10, "Devices": 2, "Hours": 0, "GB": -1, "Models": 3}
PACKAGE = dict(Limits=LIMITS, Months=6)
CONTRACT = dict(number="A-7", owner="杨经理", service="仓库巡检", start="2026-02-01",
                end="2026-08-01", purpose="开通", **PACKAGE)


class Ledger:
    def __init__(self):
        self.calls, self.done, self.codes = [], {}, {}
        self.boxes, self.refs = {}, {}
        zero = dict(Streams=0, Devices=0, Models=0)
        self.balance = dict(Limits={k: 0 for k in LIMITS}, Until=0, Used=zero, Reserved=dict(zero))
        self.events = []
        self.now = int(time.time())
        self.opening = dict(Revision=0, Time=self.now, Action="opening", Actor=0, Request="", Project=0,
                            Before=copy.deepcopy(self.balance), After=copy.deepcopy(self.balance))
        self.timeout = False

    def append(self, action, rid, after, **extra):
        self.events.append(dict(Revision=len(self.events)+1, Actor=1, Project=0, Action=action, Request=rid,
                                Time=self.now, Before=copy.deepcopy(self.balance), After=copy.deepcopy(after)) | extra)
        self.balance = copy.deepcopy(after)

    def __call__(self, c):
        self.calls.append(c)
        assert c["Org"] == 5 and (c["Project"] == 0 or c["Action"] == "state")
        op = c["Action"]
        rev = len(self.events)
        if op == "state":
            return dict(self.balance, Revision=rev, Codes=list(self.codes.values()),
                        Boxes=self.boxes.get(c["Project"], []), Refs=self.refs)
        if op == "journal":
            start = c["Revision"]
            return dict(Opening=self.opening, Current=self.balance, Rows=self.events[start:start+2], Revision=rev)
        rid = c["Request"]
        if rid in self.done:
            assert c == self.done[rid][0]
            return dict(self.done[rid][1], Repeated=True)
        if c["Revision"] != rev:
            raise Conflict("账户已变化，请刷新后重新核对")
        out = {}
        changes = {}
        after = copy.deepcopy(self.balance)
        if op == "issue":
            assert c["Limits"] == LIMITS
            code = "C4-" + rid
            self.codes[code] = dict(Request=rid, Suffix=code[-6:], Redeemed=0, **PACKAGE)
            out["Code"] = code
            changes.update(Issue=rid, Added=c["Limits"], Months=c["Months"])
        elif op == "voidCode":
            matching = [key for key, v in self.codes.items() if v["Request"] == c["ID"] and not v["Redeemed"]]
            if not matching:
                raise Conflict("仅可作废本客户尚未激活的授权码")
            del self.codes[matching[0]]
            changes.update(Issue=c["ID"])
        elif op in ("activate", "quote"):
            v = self.codes.get(c["Code"])
            if not v or v["Redeemed"]:
                raise Conflict("授权码无效或已激活")
            if op == "quote":
                return dict(Added=LIMITS, **PACKAGE)
            v["Redeemed"] = self.now
            after.update(Limits=LIMITS, Until=self.now + 86400)
            changes.update(Issue=v["Request"], Added=LIMITS, Months=6)
        else:
            raise AssertionError(c)
        self.append(op, rid, after, **changes)
        self.done[rid] = (dict(c), out)
        if self.timeout:
            self.timeout = False
            raise OSError("lost response")
        return out


@pytest.fixture
def sales_api(tmp_path, monkeypatch):
    app = Flask(__name__, instance_path=str(tmp_path / "app"))
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///" + str(tmp_path / "sales.db"),
                      JWT_SECRET_KEY="test-only" * 5, EDGE_PREVIEW_WRITES=True, EDGE_V4_PREVIEW=True)
    db.init_app(app)
    jwt.init_app(app)
    spec = importlib.util.spec_from_file_location("sales_api", Path(__file__).parent / "routes/v5_contracts.py")
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    app.register_blueprint(api.v5_contracts_bp)
    legacy = Blueprint("legacy", __name__)
    account_preview.attach_account(legacy, None)
    app.register_blueprint(legacy)
    who = SimpleNamespace(id=1, is_admin=True, context=None, allowed={5, 6}, deny=set())
    ledger = Ledger()
    monkeypatch.setattr(account_preview, "call", ledger)
    monkeypatch.setattr(account_preview, "usage", lambda org: dict(Hours=2, GB=1.5, Trained=3))
    for mod in (sales, account_preview, api):
        monkeypatch.setattr(mod, "current_context", lambda u: u.context)
    for mod in (sales, account_preview, security):
        monkeypatch.setattr(mod, "has_perm", lambda u, p: p not in u.deny)
    for mod in (sales, account_preview):
        monkeypatch.setattr(mod, "active_org", lambda org: org in (5, 6))
    monkeypatch.setattr(sales, "org_map", lambda: {k: SimpleNamespace(dept_name=str(k)) for k in (5, 6)})
    monkeypatch.setattr(sales, "operation_org_ids", lambda u, p: u.allowed)
    monkeypatch.setattr(tenant_scope, "bind", lambda u: None)

    @app.before_request
    def login():
        g.current_user = who

    with app.app_context():
        db.create_all()
        db.session.add(User(id=2, username="reviewer", password_hash="unused"))
        db.session.commit()
        token = create_access_token(identity="1")

    client = app.test_client()

    def call(action="", status=200, org=5, **body):
        path = BASE + ("/options" if action == "options" else f"/{org}" + ("/" + action if action else ""))
        read = not action or action.startswith("statement") or action == "options"
        res = client.open(path, method="GET" if read else "POST", json=None if read else body,
                          headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == status, res.get_data(as_text=True)
        if "format=csv" in action:
            return res
        return res.json.get("data")

    yield app, who, ledger, call
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_platform_cannot_issue_via_legacy_api_but_can_offer_shared_template(sales_api):
    app, _, ledger, call = sales_api
    with app.app_context():
        headers = {"Authorization": "Bearer " + create_access_token(identity="1")}
    client = app.test_client()
    response = client.post("/accounts/5/0", headers=headers, json=dict(
        Action="issue", Request="f"*32, Revision=0, **PACKAGE))
    assert response.status_code == 403
    assert not ledger.calls
    response = client.post("/accounts/5/templates", headers=headers, json=dict(name="通用", **PACKAGE))
    assert response.status_code == 200, response.get_data(as_text=True)
    [item] = call()["templates"]
    assert item["Limits"] == LIMITS and item["name"] == "通用"
    call("client", company="试点", contact="客户负责人")
    call("create", templateId=item["id"], **CONTRACT)
    assert call()["rows"][0]["status"] == "draft"
    assert not ledger.codes


def paid(call):
    call("client", company="苏州甲公司", contact="王女士")
    call("create", **CONTRACT)
    call("pay", number="A-7", version=1, proof="PAY-7")


def test_access_requires_separate_platform_appointment(sales_api):
    app, actor, ledger, call = sales_api
    assert len(call("options")["customers"]) == 2
    call("appointment", username="reviewer", roles=["review"])
    actor.id, actor.is_admin, actor.context = 2, False, 5
    assert [c["id"] for c in call("options")["customers"]] == [5]
    call("appointment", 403, username="reviewer", roles=["issue"])
    call("create", 403, **CONTRACT)
    call("issue", 403, number="A-7")
    call(org=6, status=403)
    assert "review" in call()["roles"]
    actor.deny.add("ai:contracts:review")
    assert "review" not in call()["roles"]
    actor.allowed.clear()
    call(status=403)
    actor.is_admin = True
    call("appointment", 403, username="reviewer", roles=["issue"])
    actor.context = None
    call("appointment", username="reviewer", roles=[], version=1)
    app.config["EDGE_PREVIEW_WRITES"] = False
    call("client", 403, company="甲", contact="乙")


def test_template_snapshot_and_separation(sales_api):
    app, actor, ledger, call = sales_api
    call("create", 400, **CONTRACT)
    call("client", company="甲", contact="乙")
    call("template", name="A", **PACKAGE)
    call("template", 409, name="A", **PACKAGE)
    tid = call()["templates"][0]["id"]
    call("create", 400, **dict(CONTRACT, Months=12, templateId=tid))
    call("create", 400, **dict(CONTRACT, purpose="续期"))
    call("create", 400, **dict(CONTRACT, Months=True))
    call("create", **dict(CONTRACT, templateId=tid))
    call("create", 409, **CONTRACT)
    call("client", version=1, company="新名称", contact="乙")
    assert call()["rows"][0]["company"] == "甲"
    call("issue", 409, number="A-7", version=1)
    call("pay", number="A-7", version=1, proof="CONF")
    call("review", 403, number="A-7", version=2, approved=True)
    actor.id = 2
    call("review", number="A-7", version=2, approved=False, reason="缺少凭证号")
    actor.id = 1
    call("pay", 409, number="A-7", version=2, proof="NEW")
    call("pay", number="A-7", version=3, proof="NEW")
    actor.id = 2
    call("review", number="A-7", version=4, approved=True)
    actor.id = 1
    call("issue", 403, number="A-7", version=5)


@pytest.mark.parametrize("action", ["issue", "void"])
def test_disabled_issuer_can_be_replaced_without_duplicate_order(sales_api, action):
    app, actor, ledger, call = sales_api
    paid(call)
    actor.id = 2
    call("review", number="A-7", version=2, approved=True)
    if action == "void":
        call("issue", number="A-7", version=3)
    version = 3 if action == "issue" else 5
    ledger.timeout = True
    call(action, 503, number="A-7", version=version, reason="订单需更正")
    original = dict(ledger.calls[-1])
    actor.id = 3
    kwargs = dict(number="A-7", version=version+1)
    assert not call()["rows"][0]["canHandover"]
    call(action, 403, **kwargs, handoverReason="未停用")
    with app.app_context():
        db.session.get(User, 2).status = "1"
        db.session.commit()
    actor.id = 1
    call(action, 403, **kwargs, handoverReason="收款人")
    actor.id = 3
    assert call()["rows"][0]["canHandover"]
    call(action, 400, **kwargs)
    call(action, **kwargs, handoverReason="转交单-10")
    assert ledger.calls[-1] == original
    assert len(ledger.events) == (1 if action == "issue" else 2)
    [log] = [item for item in call()["logs"] if item.get("previousActor")]
    assert log["actor"] == 3 and log["previousActor"] == 2 and log["reason"] == "转交单-10"


def test_timeout_replay_void_reissue_and_customer_activation(sales_api):
    app, actor, ledger, call = sales_api
    paid(call)
    actor.id = 2
    call("review", number="A-7", version=2, approved=True)
    ledger.timeout = True
    call("issue", 503, number="A-7", version=3)
    assert call()["rows"][0]["status"] == "issuing"
    actor.id = 3
    call("issue", 403, number="A-7", version=4)
    actor.id = 2
    original = call("issue", number="A-7", version=4)["code"]
    assert len(ledger.codes) == len(ledger.events) == 1
    assert original not in str(call())
    call("issue", 409, number="A-7", version=5)
    call("void", number="A-7", version=5, reason="误发")
    assert not ledger.codes
    new = call("issue", number="A-7", version=7)["code"]
    assert new != original
    actor.id, actor.context, actor.is_admin = 4, 5, False
    customer = call()
    assert "logs" not in customer and "proof" not in customer["rows"][0]
    call("activate", 409, Code=original, Request="a"*32, Revision=3)
    assert call("quote", Code=new, Request="a"*32, Revision=3)["Limits"] == LIMITS
    claim = dict(Code=new, Request="b"*32, Revision=3)
    call("activate", **claim)
    assert call("activate", **claim)["Repeated"]
    assert len(ledger.events) == 4
    assert call()["rows"][0]["status"] == "activated"
    actor.id, actor.context, actor.is_admin = 2, None, True
    call("void", 409, number="A-7", version=9, reason="已激活")
    assert call()["rows"][0]["status"] == "activated"
    with app.app_context():
        stored = str([r.data for r in ControlRecord.query.all()])
        assert new not in stored and original not in stored


def test_statement_carries_reservations_and_hides_other_projects(sales_api):
    app, actor, ledger, call = sales_api
    month = v5_statement.datetime.now(v5_statement.CST).strftime("%Y-%m")
    after = copy.deepcopy(ledger.balance)
    after.update(Limits=LIMITS)
    ledger.append("activate", "r0", after, Added=LIMITS, Months=6)
    after["Reserved"]["Streams"] = 2
    ledger.append("deploy", "r1", after, Project=3, Device="device-1")
    after["Reserved"]["Streams"] = 0
    after["Used"]["Streams"] = 2
    ledger.append("hardwareOK", "r2", after, Project=3, Device="device-1", Order="r1")
    ledger.append("deploy", "r3", after, Project=99, Device="private-device")
    with app.app_context():
        db.session.add(Project(id=3, org=5, owner=1, name="local"))
        db.session.add(FleetJob(id="r1", project=3, device="device-1", author=1, op="deploy", seq=1,
                                created=1, due=2, state="done", detail={}))
        db.session.commit()
    url = "statement?month=" + month
    data = call(url)
    streams = data["items"][3]
    assert streams["free"] == 8 and streams["taken"] == 2 and streams["held"] == 0
    assert data["rows"][1]["reserved"]["Streams"] == 2
    assert data["items"][1]["free"] == -1 and data["items"][1]["used"] == 1.5
    assert not data["problems"] and data["count"] == 4
    assert "private-device" not in str(data)
    csv = call(url+"&format=csv").data.decode("utf-8-sig")
    assert "无限制" in csv and "其他项目" in csv and "private-device" not in csv
    assert v5_statement.printable(" =SUM(A1)") == "' =SUM(A1)"
    actor.is_admin, actor.context = False, 5
    actor.deny.add("ai:contracts:reconcile")
    call(url, 403)
    actor.deny.clear()
    with app.app_context():
        assert sales.records(5, "v5_entry").count() == 5
    ledger.balance["Used"]["Streams"] = 0
    call(url, 409)


def test_opening_omission_and_incomplete_migration(sales_api):
    app, actor, ledger, call = sales_api
    month = v5_statement.datetime.now(v5_statement.CST).strftime("%Y-%m")
    url = "statement?month=" + month
    # Go omits Incomplete when false. A brand new account still has a valid statement.
    assert call(url)["incomplete"] is False
    with app.app_context():
        sales.records(5, "v5_entry").delete()
        db.session.commit()
    ledger.opening.update(Incomplete=True, Time=ledger.now)
    if v5_statement.period(month)[0] < ledger.now:
        assert call(url)["incomplete"] is True
    call("statement?month=2000-01", 409)


def issued(actor, call):
    paid(call)
    actor.id = 2
    call("review", number="A-7", version=2, approved=True)
    return call("issue", number="A-7", version=3)["code"]


def test_dispute_freezes_only_matching_code_and_requires_independent_correction(sales_api):
    app, actor, ledger, call = sales_api
    code = issued(actor, call)
    call("freeze", number="A-7", version=5, reason="收款凭证需复核")
    call("void", 409, number="A-7", version=6, reason="待复核")
    row = call()["rows"][0]
    assert row["frozen"] and "codeHash" not in row
    resolution = dict(number="A-7", version=6, reason="银行已复核", reference="附单-123")
    call("correct", 403, **resolution)
    actor.id, actor.context, actor.is_admin = 4, 5, False
    assert "dispute" not in call()["rows"][0]
    call("correct", 403, **resolution)
    claim = dict(Code=code, Request="c"*32, Revision=1)
    call("quote", 403, **claim)
    call("activate", 403, **claim)
    # Same suffix with different high-entropy bytes must not block another valid code.
    with app.test_request_context():
        sales.guard_activation(5, "C4-0000" + code[-6:])
    assert len(ledger.events) == 1
    actor.id, actor.context, actor.is_admin = 1, None, True
    call("correct", **resolution)
    audit = [x for x in call()["logs"] if x["action"] in ("争议冻结", "更正并解冻")]
    assert len(audit) == 2 and audit[0]["dispute"] == audit[1]["dispute"] == row["dispute"]
    assert audit[0]["reference"] == "附单-123" and audit[0]["actor"] != audit[1]["actor"]
    actor.id, actor.context, actor.is_admin = 4, 5, False
    call("activate", **claim)
    assert call()["rows"][0]["status"] == "activated"


def test_reconcile_one_daily_pass_then_manual_contract_mismatch(sales_api, monkeypatch):
    app, actor, ledger, call = sales_api
    code = issued(actor, call)
    from services import organization_auth
    monkeypatch.setattr(organization_auth, "active_org", lambda org: org == 5)
    with app.app_context():
        assert v5_statement.daily()
        attempts = len(ledger.calls)
        assert v5_statement.daily()
        assert attempts == len(ledger.calls)
        assert sales.records(5, "v5_reconcile").count() == 1
    assert not call()["lastCheck"]["issues"]
    ledger.codes[code]["Months"] += 1
    result = call("recheck")
    assert result["issues"] == {"合同权益与账本授权码不符": 1}
    assert call()["rows"][0]["frozen"]
    call("recheck")
    assert len([x for x in call()["logs"] if x["action"] == "争议冻结"]) == 1
    actor.id, actor.context, actor.is_admin = 4, 5, False
    call("recheck", 403)
    call("activate", 403, Code=code, Request="f"*32, Revision=1)


def test_reconcile_installations_shared_models_and_receipts(sales_api):
    app, actor, ledger, call = sales_api
    with app.app_context():
        db.session.add(Project(id=3, org=5, owner=1, name="local"))
        db.session.commit()
    ledger.boxes[3] = [dict(ID="a", Project=3, Apps=dict(
        a=dict(Streams=1, Models=["shared"]), b=dict(Streams=2, Models=["shared"])))]
    ledger.refs = dict(shared=2)
    after = dict(ledger.balance, Used=dict(Streams=3, Models=1, Devices=1))
    ledger.append("hardwareOK", "ack", after, Project=3, Device="a", Order="r7")
    assert call("recheck")["issues"] == {"设备回执与订单状态不符": 1}
    with app.app_context():
        db.session.add(FleetJob(id="r7", project=3, device="a", author=1, op="deploy", seq=1,
                                created=1, due=2, state="done", detail={}))
        db.session.commit()
    assert not call("recheck")["issues"]
    ledger.refs = dict(shared=1)
    assert call("recheck")["issues"] == {"安装引用与设备、路数或模型占用不符": 1}


def test_daily_worker_registers_once_per_process_and_is_disabled_in_tests(sales_api, monkeypatch):
    app, actor, ledger, call = sales_api
    started = []

    class FakeWorker:
        def __init__(self, **kw):
            self.kw = kw

        def start(self):
            started.append(self)

        def is_alive(self):
            return True

    monkeypatch.setattr(v5_statement.threading, "Thread", FakeWorker)
    app.config["EDGE_HARDWARE_ONLY"] = True
    v5_statement.start_worker(app)
    assert not started
    app.testing = False
    v5_statement.start_worker(app)
    v5_statement.start_worker(app)
    assert len(started) == 1 and started[0].kw["daemon"]
