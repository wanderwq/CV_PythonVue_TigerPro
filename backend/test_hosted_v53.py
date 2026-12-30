"""Offline V5.3 boundary tests. Local in-memory fleet, no listener or remote endpoint."""
import base64
import importlib.util
import io
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from extensions import db
from models.project import ControlRecord, DeviceClaim, FleetJob, FleetNode
from services import hosted_v53 as service


spec=importlib.util.spec_from_file_location("test_gateway",Path(__file__).resolve().parents[1]/"deploy/cloud-edge/vlm_gateway.py")
gateway=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gateway)

DEVICE="a"*32
BINDING="b"*32
MODEL="Qwen3-VL-4B-Instruct"
APP="p5-native-vlm"
DIGEST="e"*64


@pytest.fixture
def fleet(tmp_path,monkeypatch):
    app=Flask(__name__,instance_path=str(tmp_path))
    app.config["SQLALCHEMY_DATABASE_URI"]="sqlite://"
    db.init_app(app)
    with app.app_context():
        db.create_all()
        now=service.fleet.now()
        job=FleetJob(id="d"*32,device=DEVICE,project=8,author=4,op="bind",seq=2,created=now,
                     due=0,state="done",detail={"order":{"Org":7}})
        node=FleetNode(id=DEVICE,org=7,project=8,seq=3)
        claim=DeviceClaim(id=DEVICE,org=7,project=8,seq=3,expiry=now+600)
        record=ControlRecord(org=7,project=8,actor=4,kind="v5binding",subject=DEVICE,
                             data=dict(order=job.id,binding=BINDING))
        db.session.add_all([node,claim,record,job])
        db.session.commit()
        box=dict(ID=DEVICE,Project=8,Real=True,Apps={})
        monkeypatch.setattr(service.fleet.account,"call",Mock(return_value=dict(Boxes=[box])))
        monkeypatch.setattr(service.publications,"product_versions",lambda:[dict(engine="vlm",models=["native-"+MODEL])])
        msg=dict(device=DEVICE,binding=BINDING,seq=3,time=now,nonce="f"*32,model=MODEL,session="1"*32,purpose="manual")
        yield SimpleNamespace(box=box,node=node,claim=claim,msg=msg)


def test_manual_does_not_require_deployment_and_nonce_is_single_use(fleet):
    service.admit(DEVICE,7,8,fleet.msg)
    assert fleet.box["Apps"]=={}
    with pytest.raises(Forbidden):
        service.admit(DEVICE,7,8,fleet.msg)


def test_hosted_is_scoped_to_active_owner_and_enabled_device(fleet):
    for org,pid in [(6,8),(7,9)]:
        with pytest.raises(Forbidden):
            service.admit(DEVICE,org,pid,fleet.msg)
    for change in [dict(time=0),dict(seq=4),dict(model="other"),dict(binding="0"*32),dict(session="bad")]:
        with pytest.raises(Forbidden):
            service.admit(DEVICE,7,8,dict(fleet.msg,**change))
    fleet.node.pending="1"*32
    with pytest.raises(Forbidden):
        service.admit(DEVICE,7,8,fleet.msg)
    fleet.node.pending=None
    fleet.claim.frozen=True
    with pytest.raises(Forbidden):
        service.admit(DEVICE,7,8,fleet.msg)
    fleet.claim.frozen=False
    fleet.box["Real"]=False
    with pytest.raises(Forbidden):
        service.admit(DEVICE,7,8,fleet.msg)


def test_application_requires_exact_model_stream_and_contract(fleet):
    msg=dict(fleet.msg,purpose="application",app=APP,digest=DIGEST)
    with pytest.raises(Forbidden):
        service.admit(DEVICE,7,8,msg)
    valid=dict(Models=["native-"+MODEL,"object-detection"],Streams=1,Contract={"Digest":DIGEST})
    for change in [dict(Streams=0),dict(Models=["object-detection"]),dict(Contract={"Digest":"wrong"})]:
        fleet.box["Apps"][APP]=dict(valid,**change)
        with pytest.raises(Forbidden):
            service.admit(DEVICE,7,8,msg)
    fleet.box["Apps"][APP]=valid
    service.admit(DEVICE,7,8,msg)


def request_data():
    url="data:image/jpeg;base64,"+base64.b64encode(b"\xff\xd8\xffstub\xff\xd9").decode()
    content=[dict(type="text",text="sample question"),dict(type="image_url",image_url=dict(url=url))]
    body=dict(model=MODEL,max_tokens=256,messages=[dict(role="user",content=content)])
    return dict(body=body,model=MODEL,purpose="manual",device=DEVICE,org=7,expires=time.time()+10)


def test_gateway_projects_inputs_and_only_allows_formal_system_messages():
    req=request_data()
    req["body"]["extra"]="ignored"
    assert "extra" not in gateway.clean(req,MODEL)
    req["body"]["messages"].insert(0,dict(role="system",content="Review this sample"))
    with pytest.raises(ValueError):
        gateway.clean(req,MODEL)
    req["purpose"]="application"
    assert gateway.clean(req,MODEL)["messages"][0]["role"]=="system"
    req["body"]["messages"][1]["content"][1]["image_url"]["url"]="https://example.invalid/"
    with pytest.raises(ValueError):
        gateway.clean(req,MODEL)


@pytest.fixture
def pool(monkeypatch):
    worker=object.__new__(gateway.Worker)
    worker.server=SimpleNamespace(cfg=dict(endpoint="https://example.invalid",model=MODEL,device=DEVICE))
    session=MagicMock()
    monkeypatch.setattr(gateway.requests,"Session",session)
    client=session.return_value.__enter__.return_value
    response=client.request.return_value.__enter__.return_value
    response.status_code=200
    return worker,client,response


def test_pool_pinned_model_and_no_redirects(pool):
    worker,client,response=pool
    req=request_data()
    assert worker.run_model(dict(req,expires=0))==dict(error="expired")
    with pytest.raises(ValueError):
        worker.run_model(dict(req,model="other"))
    client.request.assert_not_called()
    response.raw.read.return_value=json.dumps(dict(data=[{"id":MODEL},{"id":"another"}])).encode()
    assert worker.run_model(dict(req,purpose="models"))==dict(data=[{"id":MODEL}])
    assert not client.request.call_args.kwargs["allow_redirects"]
    assert client.trust_env is False
    response.status_code=302
    assert worker.run_model(req)==dict(error="offline")
    response.status_code=200
    response.raw.read.return_value=json.dumps(dict(choices=[{"message":{"content":"answer"}}],model="other")).encode()
    with pytest.raises(ValueError):
        worker.run_model(req)
    assert not gateway.Worker.busy


def test_pool_rejects_nonpilot_device_and_redacts_logs(pool,capsys):
    worker,client,response=pool
    worker.request=Mock()
    worker.rfile=io.BytesIO((json.dumps(dict(request_data(),device="2"*32))+"\n").encode())
    worker.wfile=io.BytesIO()
    worker.handle()
    assert json.loads(worker.wfile.getvalue())==dict(error="invalid")
    client.request.assert_not_called()
    logs=capsys.readouterr().out
    assert "sample question" not in logs and "image/jpeg" not in logs


def test_priority_and_tenant_rotation(monkeypatch):
    a,b,c=(False,7,'x',0),(False,7,'y',1),(False,9,'z',2)
    monkeypatch.setattr(gateway.Worker,'last',(7,'x'))
    monkeypatch.setattr(gateway.Worker,'queue',[a,b])
    assert gateway.Worker.next_request()==b
    gateway.Worker.queue.append(c)
    assert gateway.Worker.next_request()==c
    high=(True,7,'x',3)
    gateway.Worker.queue.append(high)
    assert gateway.Worker.next_request()==high


def test_sample_filter_before_any_network_io(pool):
    worker,client,_=pool
    worker.server.cfg['sample_sha256']='0'*64
    with pytest.raises(ValueError):
        worker.run_model(request_data())
    client.request.assert_not_called()
