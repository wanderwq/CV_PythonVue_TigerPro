"""Maintenance authorization and durable rollout links with an isolated device stub."""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

from extensions import db
from models.project import FleetJob, FleetNode
from services import fleet, v5_events


@pytest.fixture
def env(tmp_path,monkeypatch):
    app=Flask(__name__,instance_path=str(tmp_path))
    app.config.update(TESTING=True,SQLALCHEMY_DATABASE_URI="sqlite:///"+str(tmp_path/"fleet.db"))
    db.init_app(app)
    monkeypatch.setitem(sys.modules,"routes.projects",SimpleNamespace(project_for=lambda pid:None))
    spec=importlib.util.spec_from_file_location("maintenance_ops",Path(__file__).parent/"routes"/"v5_ops.py")
    ops=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ops)
    admin=SimpleNamespace(id=1,is_admin=True)
    for mod in (fleet,ops):
        monkeypatch.setattr(mod,"current_user",lambda:admin)
    monkeypatch.setattr(fleet,"has_perm",lambda *args:True)
    monkeypatch.setattr(fleet,"now",lambda:1000)
    monkeypatch.setattr(fleet,"TRUST",tmp_path)
    monkeypatch.setattr(fleet,"peer",lambda *args:("test-cert",7,8))
    monkeypatch.setattr(fleet,"pack",lambda *args:b"test-packet")
    calls=[]
    def ledger(c):
        calls.append(c["Action"])
        if c["Action"]=="state":
            return dict(Revision=11,Until=2000,Boxes=[])
        if c["Action"]=="intent":
            return dict(Desired={})
        return {}
    monkeypatch.setattr(fleet.account,"call",ledger)
    (tmp_path/"suite").mkdir()
    (tmp_path/"suite"/"latest").write_text("7.6.2")
    for version in ("7.6.2","7.6.0"):
        (tmp_path/"suite"/(version+".tgz")).write_bytes(b"version")
    with app.app_context():
        db.create_all()
        node=FleetNode(id="1"*32,org=7,project=8,seq=3,seen=999,
            status=dict(version="7.6.1",suiteSession="current",previousSuite="7.6.0",
                        usage={},v5Health=dict(ready=True,blockers=[],approval={})))
        plan=v5_events.row(dict(org=7,project=8,device="",binding=""),"rollout","4"*32,
                           dict(actor=1,targets=[node.id],jobs=[],version="7.6.2"),"waiting")
        db.session.add(node)
        db.session.commit()
        yield SimpleNamespace(node=node,plan=plan,ops=ops,scope=dict(Org=7,Project=8,Actor=1),
                              device=node.id,ledger=ledger,calls=calls,tmp=tmp_path)
        db.session.remove()
        db.engine.dispose()


def permit(env,version="7.6.2",until=1050,session="3"*32,ready=True):
    health=dict(ready=ready,blockers=[],approval=dict(version=version,until=until,session=session))
    env.node.status=dict(env.node.status,v5Health=health)
    db.session.commit()


def submit(env,op,**extra):
    return fleet.submit(env.scope,dict(op=op,request="9"*32,device=env.device,confirm=env.device,**extra))


def boxes(env):
    return [dict(device=env.device,approved="7.6.2",issues=[],version="7.6.1",health=dict(ready=True))]


@pytest.mark.parametrize("op,version",[("upgrade","7.6.2"),("restore","7.6.0"),("reboot","7.6.1")])
def test_single_device_routes_require_matching_approval_and_clip_expiry(env,op,version):
    with pytest.raises(ValueError,match="批准"):
        submit(env,op)
    permit(env,"7.9.9")
    with pytest.raises(ValueError,match="批准"):
        submit(env,op)
    permit(env,version,ready=False)
    with pytest.raises(ValueError,match="健康"):
        submit(env,op)
    permit(env,version,until=1050)
    with pytest.raises(ValueError,match="批准"):
        submit(env,op,due=1050)
    assert not FleetJob.query.count() and not env.node.pending and op not in env.calls
    order=submit(env,op,due=1020)
    job=db.session.get(FleetJob,order["id"])
    assert job.state=="queued" and job.detail["extra"]["until"]==1050
    assert fleet.payload(job)["v5Approval"]==dict(session="3"*32,version=version)
    fleet.check_maintenance_order(env.node,job)
    permit(env,version,session="2"*32)
    with pytest.raises(ValueError,match="许可或会话"):
        fleet.check_maintenance_order(env.node,job)


def test_missing_health_is_not_a_legacy_override(env):
    status=dict(env.node.status)
    del status["v5Health"]
    env.node.status=status
    db.session.commit()
    with pytest.raises(ValueError,match="健康"):
        submit(env,"upgrade")
    env.node.status=dict(status,version="7.5.2")
    db.session.commit()
    job=db.session.get(FleetJob,submit(env,"upgrade")["id"])
    assert job.state=="queued" and "v5Approval" not in fleet.payload(job)
    env.node.status=dict(status,version="7.6.0")
    db.session.commit()
    with pytest.raises(ValueError,match="缺少现场许可"):
        fleet.check_maintenance_order(env.node,job)
    job.state="preparing"
    db.session.commit()
    with pytest.raises(ValueError,match="缺少现场许可"):
        fleet.resume(env.node,job,None)
    fleet.cancel_unclaimed(env.scope,job)
    assert env.calls[-1]=="hardwareFail"


def test_app_delivery_remains_independent_of_maintenance(env,monkeypatch):
    app=dict(ID="p5-x",Version=1,Streams=1,Contract=dict(Runtime="se7-yolo11-v1"))
    monkeypatch.setattr(fleet.account,"validated",lambda d,s:dict(d,App=app))
    monkeypatch.setattr(fleet,"delivery_manifest",lambda a:dict(dependencies=[]))
    assert submit(env,"deploy",App=app)["state"]=="queued"
    assert env.calls==["state","deploy","intent"]


def test_preparation_crash_keeps_link_and_retry_never_advances(env,monkeypatch):
    permit(env)
    plan_id=env.plan.id
    def outage(c):
        if c["Action"]=="upgrade":
            raise OSError("simulated interruption")
        return env.ledger(c)
    monkeypatch.setattr(fleet.account,"call",outage)
    with pytest.raises(OSError):
        env.ops.advance_rollout(env.plan,boxes(env),0)
    db.session.rollback()
    db.session.remove()
    plan=db.session.get(v5_events.Entry,plan_id)
    job=FleetJob.query.one()
    node=db.session.get(FleetNode,env.device)
    assert job.state=="preparing" and node.pending==job.id
    assert plan.data["jobs"]==[dict(device=node.id,order=job.id)]
    assert env.ops.readiness(plan,boxes(env))["gate"]=="blocked"
    env.ops.advance_rollout(plan,[],0)
    assert FleetJob.query.count()==1
    monkeypatch.setattr(fleet.account,"call",env.ledger)
    fleet.resume(node,job,None)
    assert job.state=="queued" and env.calls.count("upgrade")==1


def test_orphan_repair_checks_identity_and_never_dispatches(env):
    permit(env)
    env.ops.advance_rollout(env.plan,boxes(env),0)
    j=FleetJob.query.one()
    env.plan.data=dict(env.plan.data,jobs=[])
    j.state="done"
    env.node.pending=None
    env.node.status=dict(env.node.status,version="7.6.2",v5Health=dict(ready=True,blockers=[],approval={}))
    db.session.commit()
    env.ops.advance_rollout(env.plan,[],0)
    db.session.commit()
    assert env.plan.data["jobs"][0]["order"]==j.id
    assert env.calls.count("upgrade")==1
    assert env.ops.readiness(env.plan,[dict(boxes(env)[0],version="7.6.2")])["gate"]=="done"
    env.plan.data=dict(env.plan.data,jobs=[])
    j.project=9
    db.session.commit()
    with pytest.raises(ValueError,match="不一致"):
        env.ops.advance_rollout(env.plan,[],0)
    assert not env.plan.data["jobs"] and env.calls.count("upgrade")==1


def test_precommit_failure_leaves_no_orphan(env,monkeypatch):
    permit(env)
    def fail(*args):
        raise ValueError("changed package")
    monkeypatch.setattr(fleet,"payload",fail)
    with pytest.raises(ValueError,match="changed package"):
        env.ops.advance_rollout(env.plan,boxes(env),0)
    db.session.rollback()
    assert not env.plan.data["jobs"] and not env.node.pending and not FleetJob.query.count()
    assert env.calls==["state"]
