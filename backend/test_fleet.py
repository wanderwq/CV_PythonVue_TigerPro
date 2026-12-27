from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import FleetJob,FleetNode
from services import fleet


@pytest.fixture
def relay(tmp_path,monkeypatch):
    app=Flask(__name__,instance_path=str(tmp_path))
    app.config["SQLALCHEMY_DATABASE_URI"]="sqlite://"
    db.init_app(app)
    monkeypatch.setattr(fleet,"current_user",lambda:SimpleNamespace(is_admin=False))
    monkeypatch.setattr(fleet,"has_perm",lambda u,p:True)
    with app.app_context():
        db.create_all()
        yield


def test_project_registration(relay,tmp_path,monkeypatch):
    device="e"*32
    monkeypatch.setattr(fleet,"TRUST",tmp_path)
    monkeypatch.setattr(fleet,"identity",lambda path:device)
    (tmp_path/(device+".pem")).touch()
    (tmp_path/(device+".scope")).write_text("8101 1")
    assert fleet.peer(device,1,8101)[1:]==(8101,1)
    for org,pid in [(8102,1),(8101,2)]:
        with pytest.raises(Forbidden):
            fleet.peer(device,pid,org)
    with pytest.raises(ValueError):
        fleet.peer("../bad")


def test_prevent_unsigned_instructions_and_camera_urls(relay,monkeypatch):
    for op in ("localSync","hardwareOK","intent","restore","reboot","upgrade"):
        with pytest.raises((Forbidden,ValueError)):
            fleet.access(op)
    monkeypatch.setattr(fleet.account,"validated",lambda data,scope:data)
    with pytest.raises(Forbidden):
        fleet.prepare(dict(op="camera",source="rtsp://example.invalid"),{},dict(Revision=0),"a"*32,"c"*32)


def test_ack_after_restart_requires_real_frames(relay,monkeypatch):
    device="e"*32
    rid="b"*32
    node=FleetNode(id=device,project=1,org=8101,pending=rid)
    job=FleetJob(id=rid,device=device,project=1,author=1,op="reboot",seq=1,
                 created=fleet.now(),due=0,state="sent",detail=dict(order=dict(Action="reboot")))
    db.session.add_all([node,job])
    db.session.commit()
    call=Mock(side_effect=lambda payload:dict(Revision=7,Desired=dict(Tasks=dict(t=dict(Running=True)))))
    monkeypatch.setattr(fleet.account,"call",call)
    receipt=dict(id=rid,op="reboot",ok=True,boot="a",seq=1)
    fleet.settle(node,job,receipt,dict(boot="a"))
    assert not call.called
    fleet.settle(node,job,receipt,dict(boot="b",frames={}))
    assert node.pending==rid
    fleet.settle(node,job,receipt,dict(boot="b",frames={"t":3}))
    assert node.pending is None and job.state=="done" and node.seq==1
    assert call.call_args.args[0]["Action"]=="hardwareOK"


def test_suite_bound_to_session_and_release(relay,monkeypatch,tmp_path):
    import hashlib
    monkeypatch.setattr(fleet,'TRUST',tmp_path)
    (tmp_path/'suite').mkdir()
    file=tmp_path/'suite'/'7.1.1.tgz'
    file.write_bytes(b'approved')
    rid='d'*32
    node=FleetNode(id='e'*32,project=1,org=8101,pending=rid)
    extra=dict(session='old',suite=True,version='7.1.1',packageDigest=hashlib.sha256(b'approved').hexdigest())
    job=FleetJob(id=rid,device=node.id,project=1,author=1,op="upgrade",seq=1,
                 created=fleet.now(),due=0,state="sent",detail=dict(order=dict(Action='upgrade'),extra=extra))
    db.session.add_all([node,job])
    db.session.commit()
    assert fleet.payload(job)['suiteBlob']
    file.write_bytes(b'changed')
    with pytest.raises(ValueError):
        fleet.payload(job)
    call=Mock(return_value=dict(Revision=2))
    monkeypatch.setattr(fleet.account,"call",call)
    receipt=dict(id=rid,op='upgrade',ok=True,seq=1)
    for session,version in [('old','7.1.1'),('new','7.1.0')]:
        fleet.settle(node,job,receipt,dict(suiteSession=session,version=version))
        assert not call.called
    fleet.settle(node,job,receipt,dict(suiteSession='new',version='7.1.1'))
    assert node.pending is None and job.state=='done'


def test_reassignment_only_after_receipted_unbind_and_clean_site(relay,tmp_path,monkeypatch):
    import hashlib
    from models.project import DeviceClaim
    from services import enrollment
    code='PAIR-'+'a'*32
    node=FleetNode(id='b'*32,org=7,project=4,seq=23,seen=120,
                   status={'events':[{'image':'private'}], '_local':42})
    claim=DeviceClaim(id=node.id,org=7,project=4,seq=23,expiry=fleet.now()+600,
                      proof=hashlib.sha256(code.encode()).hexdigest(),info={'version':'7.2.0'})
    db.session.add_all([node,claim])
    db.session.commit()
    scope={'Project':8,'Org':11}
    for clean,released in [(True,0),(False,23),(True,22)]:
        claim.info=dict(version='7.2.0',clean=clean,released=released)
        with pytest.raises(Forbidden):
            enrollment.resolve(tmp_path,code,scope,None)
        assert (claim.org,node.org)==(7,7)
    claim.info=dict(version='7.2.0',clean=True,released=23)
    assert enrollment.resolve(tmp_path,code,scope,None)==node.id
    assert node.org==claim.org==11 and node.project==8 and node.seq==23 and not node.seen
    assert 'events' not in node.status and 'released' not in claim.info


def test_standard_product_history_and_distinct_models(relay):
    from services import publications as p
    initial=list(p.native_catalog())
    change=dict(name='新检测配置',engine='sam3',confidence=60,previous=1)
    assert p.release_native(change,1)==2
    with pytest.raises(ValueError):
        p.release_native(change,1)
    external=dict(name='外接复核',engine='vlm',model='review-2',confidence=50,previous=0)
    assert p.release_native(external,1)==1
    updated=list(p.native_catalog())
    assert updated[-2]['Models']==initial[0]['Models']
    assert p.native_checked(initial[0])['version']==1
    assert p.native_checked(updated[-2])['version']==2
    assert updated[-1]['Models']!=initial[-1]['Models']
    with pytest.raises(ValueError):
        p.release_native(dict(external,model='../../x'),1)


def test_workload_is_aggregate_and_consistent():
    status = dict(usage={"a":2}, workload={"a": dict(tasks=1, video=1, queued=2, source="private")})
    assert fleet.running_breakdown(status)=={"a": dict(tasks=1,video=1,queued=2,image=0,other=0)}
    for invalid in (True, -1, 66, "1", 0):
        status["workload"]["a"]["video"] = invalid
        assert fleet.running_breakdown(status)=={}
    assert fleet.running_breakdown({})=={}


@pytest.mark.parametrize("op", sorted(fleet.SITE_ONLY))
def test_site_only_orders_never_reach_device_or_ledger(relay, op):
    for offline in (False, True):
        with pytest.raises(Forbidden, match="盒端"):
            fleet.submit({}, dict(op=op, offline=offline))
    with pytest.raises(Forbidden):
        fleet.access(op)
    fleet.access(op, reconcile=True)  # existing proofs/cancellations only


def test_customer_cannot_request_cloud_preview(relay):
    with pytest.raises(Forbidden):
        fleet.access("watch")
    for op in ("bind", "group", "deploy", "uninstall", "rollback", "unbind"):
        fleet.access(op)


def test_current_epoch_required_for_history_preview_and_sample_import(relay, monkeypatch):
    monkeypatch.setattr(fleet, "now", lambda: 200000)
    allowed = dict(epoch="second", alerts=True, returnSamples=False)
    e = dict(time=199991, epoch="second", returnSamples=True)
    events = [dict(e, time=1), dict(e, epoch="first"), e, dict(e, epoch=None)]
    assert fleet.approved_events({}, events) == []
    assert fleet.approved_events({"mediaConsent": dict(allowed, alerts=False)}, events) == []
    n = FleetNode(id="1"*32, status={"mediaConsent": allowed}, seen=199990)
    assert fleet.approved_events(n.status, events) == [e]
    with pytest.raises(Forbidden):
        fleet.check_sample_permission(n, e)
    allowed["returnSamples"] = True
    fleet.check_sample_permission(n, e)
    with pytest.raises(Forbidden):
        fleet.check_sample_permission(n, dict(e, returnSamples=False))
    n.seen = 199900
    with pytest.raises(Forbidden):
        fleet.check_sample_permission(n, e)


def test_stale_quota_before_order_is_rejected():
    fleet.require_quote(dict(quoteRevision=2), dict(Revision=2))
    with pytest.raises(ValueError, match="重新核对"):
        fleet.require_quote(dict(quoteRevision=2), dict(Revision=3))


@pytest.mark.parametrize("state", ["sent","offline","done","failed"])
def test_legacy_cleanup_never_releases_an_issued_packet(relay, state, monkeypatch):
    call=Mock()
    monkeypatch.setattr(fleet.account, "call", call)
    with pytest.raises(ValueError):
        fleet.cancel_unclaimed({}, SimpleNamespace(state=state, op="camera"))
    call.assert_not_called()


def test_interrupted_legacy_cancel_only_checks_ledger(relay, monkeypatch):
    job=SimpleNamespace(state="preparing",op="task",id="0"*32,device="1"*32)
    call=Mock(side_effect=fleet.account.Conflict("待确认操作不存在"))
    monkeypatch.setattr(fleet.account, "call", call)
    fleet.cancel_unclaimed({},job)
    assert call.call_count==1 and call.call_args.args[0]["Action"]=="intent"
    call.side_effect=[{"Desired":{}},{"Revision":14},{"accepted":True}]
    call.reset_mock()
    fleet.cancel_unclaimed({},job)
    assert [c.args[0]["Action"] for c in call.call_args_list]==["intent","state","hardwareFail"]
