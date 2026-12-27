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


def test_claim_preview_uses_signed_device_identity_without_registering(relay, tmp_path, monkeypatch):
    import base64
    import hashlib
    import ssl
    from models.project import DeviceClaim
    from services import enrollment

    trust = tmp_path / "trust"
    trust.mkdir()
    (trust / "cert.pem").write_text(ssl.DER_cert_to_PEM_cert(b"test authority"))
    pem = ssl.DER_cert_to_PEM_cert(b"test applicant")
    device = hashlib.sha256(b"test applicant").hexdigest()[:32]
    code = "PAIR-" + "e" * 32
    packet = dict(certificate=pem, packet=base64.b64encode(b"preview").decode())
    issued = 190000
    token = dict(device=device, purpose="enroll", seq=0, issued=issued,
                 proof=hashlib.sha256(code.encode()).hexdigest())
    monkeypatch.setattr(enrollment.time, "time", lambda: 200000)
    monkeypatch.setattr(enrollment, "unpack", lambda trust, cert, blob: token)
    result = enrollment.inspect_application(trust, code, packet)
    assert result == dict(tail=device[-6:], issued=issued, expiry=issued+86400, now=200000)
    assert result["tail"] != code[-6:]
    with pytest.raises(ValueError, match="不匹配"):
        enrollment.inspect_application(trust, "PAIR-"+"b"*32, packet)
    token["issued"] = 200000 - 86400
    with pytest.raises(ValueError, match="过期"):
        enrollment.inspect_application(trust, code, packet)
    assert DeviceClaim.query.count() == 0
    assert not list(enrollment.registry().glob("*.pem"))


def test_first_submission_guards_both_sides_of_slow_model_load(relay, monkeypatch):
    device = "d"*32
    now = [1000]
    scope = dict(Actor=1, Org=2, Project=3)
    node = FleetNode(id=device, project=3, org=2, seq=1, seen=1000, status={})
    db.session.add(node)
    db.session.commit()
    monkeypatch.setattr(fleet, "now", lambda: now[0])
    monkeypatch.setattr(fleet, "peer", lambda *args: ("cert", 2, 3))
    monkeypatch.setattr(fleet.account, "call", lambda op: dict(Revision=1, Until=3000))
    monkeypatch.setattr(fleet, "prepare", lambda *args: (dict(Action="deploy", App={}), dict(app="A")))
    resume = Mock()
    monkeypatch.setattr(fleet, "resume", resume)
    def slow(_):
        now[0] += 5
    monkeypatch.setattr(fleet, "payload", slow)
    for due in [999, 1000, 1002]:
        now[0] = 1000
        with pytest.raises(ValueError, match="预约时间已过"):
            fleet.submit(scope, dict(device=device, request="f"*32, op="deploy", due=due))
        db.session.rollback()
        assert not node.pending and FleetJob.query.count() == 0
        resume.assert_not_called()
    fleet.validate_schedule(0, 1000)
    fleet.validate_schedule(1001, 1000)


def test_resource_snapshot_filters_private_and_stale_fields(relay, monkeypatch):
    monkeypatch.setattr(fleet, "now", lambda: 1000)
    status = dict(resources=dict(maxStreams=16, activeStreams=3, warmingStreams=1, budgetMs=160,
        cycleMs=210, branchMs={"A":43.5,"secret":66}, sampledAt=999, memoryMiB=100, availableMiB=66,
        token="private"))
    node = SimpleNamespace(status=status, seen=999)
    assert fleet.resource_snapshot(node,"A",123) == dict(fresh=True, sampledAt=999, maxStreams=16,
        activeStreams=3, warmingStreams=1, budgetMs=160, cycleMs=210, memoryMiB=100, availableMiB=66,
        componentBytes=123, branchMs=43.5)
    node.seen=920
    assert fleet.resource_snapshot(node,"A",123) == dict(fresh=False,componentBytes=123)
    node.seen=999
    status["resources"]["sampledAt"]=900
    assert not fleet.resource_snapshot(node,"A",123)["fresh"]
    node.status=dict(memoryMiB=20,availableMiB=5)
    assert fleet.resource_snapshot(node,"A",0)==dict(fresh=True,sampledAt=999,componentBytes=0,
        memoryMiB=20,availableMiB=5)


def test_order_reservation_reports_increment_and_shared_model_scope():
    from services.billing import reservation_for
    order = dict(Action="deploy", Org=1, Project=7, Device="box",
                 App=dict(ID="A", Streams=3, Models=["shared","new"]))
    job = SimpleNamespace(op="deploy", project=7, device="box", state="queued", detail=dict(order=order))
    old = dict(Apps={"A":dict(Streams=2)})
    assert reservation_for(job,1,old,{"shared":2}) == dict(devices=0, streams=1, models=["new"])
    for args in [(1,None,{}),(1,old,None),(2,old,{})]:
        assert reservation_for(job,*args)["devices"] is None
    job.state="preparing"
    assert reservation_for(job,1,old,{}) == dict(devices=None,streams=None,models=None)


def test_mixed_native_quote_and_submit_require_current_version_and_delivery_perm(relay, monkeypatch):
    from flask import Blueprint, current_app
    app = current_app._get_current_object()
    app.config["EDGE_P6_PREVIEW"] = True
    scope = dict(Project=3, Org=5, Actor=1)
    device = "d"*32
    node = FleetNode(id=device, project=3, org=5, seq=0, status={"version":"7.5.1"})
    db.session.add(node)
    db.session.commit()
    mixed = "p5-native-mix-count"
    ordinary = "p5-native-yolov5"
    claim = SimpleNamespace(info={"version":"7.5.2"})
    assert "7.5.2" in fleet.native_incompatibility(mixed, node, claim)
    assert not fleet.native_incompatibility(ordinary, node, claim)
    assert fleet.native_incompatibility(mixed, SimpleNamespace(status={}), None)
    assert not fleet.native_incompatibility(mixed, SimpleNamespace(status={}), claim)
    for version in ("7.5.2","7.5.10","7.10.0"):
        assert not fleet.native_incompatibility(mixed, SimpleNamespace(status={"version":version}), None)
    monkeypatch.setattr(fleet,"permission_required",lambda perm:lambda fn:fn)
    monkeypatch.setattr(fleet.resource_hub,"enabled",lambda write:None)
    monkeypatch.setattr(fleet.account,"account_info",lambda *a:scope)
    monkeypatch.setattr(fleet,"peer",lambda *a:("cert",5,3))
    def ledger(op):
        if op["Action"] == "state":
            return dict(Revision=1,Until=fleet.now()+300,Boxes=[])
        assert op["Action"]=="hardwareQuote"
        return dict(Rows=[dict(Device=device,Accepted=True)])
    monkeypatch.setattr(fleet.account,"call",ledger)
    def validate(data, scope):
        data["App"]["Contract"] = dict(Runtime="se7-native-v1", Digest="x")
        return data
    monkeypatch.setattr(fleet.account,"validated",validate)
    monkeypatch.setattr(fleet,"download_size",lambda app:123)
    bp=Blueprint("test_relay",__name__)
    fleet.attach_fleet(bp,lambda *args:SimpleNamespace(org=5))
    app.register_blueprint(bp)

    def quote(app_id):
        with app.test_request_context("/3/fleet/quote", method="POST", json={
                "app":app_id,"version":1,"targets":[dict(device=device,streams=1)]}):
            return app.view_functions["test_relay.fleet_quote"](3).json["data"]["Rows"][0]
    def order(app_id):
        return fleet.submit(scope, dict(device=device,op="deploy",request="b"*32,
            App=dict(ID=app_id,Version=1,Streams=1)))
    assert quote(ordinary)["Accepted"]
    for fn in (quote,order):
        with pytest.raises(ValueError,match="7.5.2"):
            fn(mixed)
    assert not node.pending and FleetJob.query.count()==0
    node.status={"version":"7.5.2"}
    db.session.commit()
    assert quote(mixed)["Accepted"]
    monkeypatch.setattr(fleet,"has_perm",lambda u,p:False)
    for app_id in (mixed,ordinary):
        for fn in (quote,order):
            with pytest.raises(Forbidden):
                fn(app_id)


def test_historical_unbound_order_link_is_project_scoped_and_separate_from_draft(relay, monkeypatch):
    from flask import Blueprint, current_app
    app = current_app._get_current_object()
    app.config["EDGE_P6_PREVIEW"] = True
    monkeypatch.setattr(fleet,"permission_required",lambda p:lambda fn:fn)
    monkeypatch.setattr(fleet.resource_hub,"enabled",lambda write:None)
    monkeypatch.setattr(fleet.account,"account_info",lambda *a:dict(Project=3, Org=5, Actor=1))
    bp = Blueprint("test_archive", __name__)
    fleet.attach_fleet(bp, lambda *args:SimpleNamespace(org=5))
    app.register_blueprint(bp)
    for i in range(133):
        db.session.add(FleetJob(id=f"{i:032x}", project=4 if i==0 else 3, author=1 if i==2 else 9,
            op="unbind", device="d"*32, seq=i+1, created=i, due=0, state="done",
            detail=dict(order=dict(Action="unbind"))))
    db.session.commit()
    def found(query,i):
        with app.test_request_context(f"/3/fleet?{query}={i:032x}"):
            rows = app.view_functions["test_archive.fleet"](3).json["data"]["jobs"]
            return any(r["id"] == f"{i:032x}" for r in rows)
    assert not found("order",0)
    assert found("order",1)
    assert not found("requests",1)
    assert found("requests",2)
