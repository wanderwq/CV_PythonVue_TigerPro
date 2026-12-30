"""Real JWT and database, no network or live contracts."""
import sys
from flask import Flask
import pytest
from extensions import db, jwt
from models import User
from models.project import Project, ControlRecord
from services import account_preview, v5_statement, v5_hooks
from test_customer_workspace import api_module
from test_v5_contracts import CONTRACT, Ledger


def fixture_app(path, password):
    app=Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///"+str(path),
                      JWT_SECRET_KEY="isolated-test-"*5, EDGE_V4_PREVIEW=True, EDGE_P6_PREVIEW=True,
                      EDGE_P5_PREVIEW=True, EDGE_PREVIEW_WRITES=True, SELF_REGISTRATION=False)
    db.init_app(app)
    jwt.init_app(app)
    projects=api_module("projects")
    sys.modules["routes.projects"]=projects
    for bp in (projects.project_bp,api_module("auth").auth_bp,api_module("customers").bp,
               api_module("v5_contracts").v5_contracts_bp,api_module("v5_ops").bp):
        app.register_blueprint(bp)
    with app.app_context():
        db.create_all()
        if not db.session.get(User,1):
            admin=User(id=1,username="admin")
            admin.set_password(password)
            db.session.add(admin)
            db.session.commit()
    return app


@pytest.fixture
def cloud(tmp_path,monkeypatch):
    monkeypatch.setitem(sys.modules,"routes.projects",None)
    app=fixture_app(tmp_path/"isolated.db","test-only-admin")
    monkeypatch.setattr(v5_statement,"start_worker",lambda *_:None)
    monkeypatch.setattr(v5_hooks,"start",lambda:None)
    ledger=Ledger()
    def call(c):
        result=ledger(dict(c,Org=5))
        return dict(result,History=[],Now=ledger.now)
    monkeypatch.setattr(account_preview,"call",call)
    return app,ledger


def test_customer_journey(cloud):
    app,ledger=cloud
    client=app.test_client()
    def api(path,token=None,body=None,status=200,org=None):
        headers={"Authorization":"Bearer "+token} if token else {}
        if org:
            headers["X-Org-Id"]=str(org)
        resp=client.open("/api/"+path,method="POST" if body is not None else "GET",headers=headers,json=body)
        assert resp.status_code==status,(path,resp.status_code,resp.get_data(as_text=True)[:250])
        return resp.json["data"] if status==200 else None

    def login(username,password):
        return api("auth/login",body=dict(username=username,password=password))["token"]
    def activate(person):
        token=login(person["username"],person["password"])
        assert api("auth/info",token)["customer"]["reset"]
        api("ai/projects/accounts",token,status=403)
        api("customers/password",token,dict(password="long-test-only"))
        api("auth/info",token,status=401)
        return login(person["username"],"long-test-only")

    root=login("admin","test-only-admin")
    order=dict(CONTRACT,company="甲公司",username="customerA",name="甲经理",delivery="在线",
               features=["events","sop","apps"],order=True,proof="zero")
    first=api("customers",root,order)
    org=first["org"]
    base="customers/"+str(org)
    api("customers",root,dict(order,company="乙公司"),400)
    assert len(api("customers",root)["rows"])==1
    second=api("customers",root,dict(order,company="乙公司",username="customerB"))
    api("customers",root,org=org,status=403)
    admin=activate(first)
    api("customers/"+str(second["org"]),admin,status=403)
    api("customers",admin,status=403)
    api(base+"/members",admin,dict(features=["pt"]),400)
    cmd=dict(confirm=True,number=CONTRACT["number"],version=2)
    api(base+"/issue",admin,cmd,403)
    api(base+"/issue",root,cmd,403,org)
    api(base+"/issue",root,dict(cmd,confirm=False),403)
    result=api(base+"/issue",root,cmd)
    assert result["code"].startswith("C4-")
    api(base+"/issue",root,cmd,409)
    assert len(ledger.codes)==1
    assert result["code"] not in str(api("customers",root))
    staff=api(base+"/members",admin,dict(username="watch1",name="值班",features=["events"]))
    worker=activate(staff)
    other=api(base+"/projects",admin,dict(name="二车间"))["id"]
    def available(token):
        return [p["id"] for c in api("ai/projects/accounts",token)["customers"] for p in c["projects"]]
    assert available(worker)==[first["project"],other]
    prefix="ai/projects/"+str(first["project"])+"/operations/"
    api(prefix+"events",worker)
    api(prefix+"sop",worker,status=403)
    api(base,worker,status=403)
    api("ai/projects/"+str(second["project"])+"/operations/events",worker,status=403)
    entry=api(base,admin)["members"][-1]
    restricted=dict(entry,features=["sop"],projects=[first["project"]],all=False)
    api(base+"/members",admin,restricted)
    api("auth/info",worker,status=401)
    api(base+"/members",admin,restricted,status=409)
    worker=login("watch1","long-test-only")
    assert available(worker)==[first["project"]]
    api(prefix+"sop",worker)
    api(prefix+"events",worker,status=403)
    api("ai/projects/"+str(other)+"/operations/sop",worker,status=403)
    current=api(base,admin)["members"][-1]
    api(base+"/members",admin,dict(current,projects=[]))
    worker=login("watch1","long-test-only")
    assert available(worker)==[]
    api(base+"/members",admin,dict(api(base,admin)["members"][-1],enabled=False))
    api("auth/info",worker,status=401)
    api(base+"/status",root,dict(enabled=False,confirm="甲公司",version=1))
    api("auth/info",admin,status=401)
    api(base+"/status",root,dict(enabled=True,confirm="甲公司",version=2))
    api("auth/info",admin,status=401)
    api("auth/login",body=dict(username="watch1",password="long-test-only"),status=403)
    admin=login("customerA","long-test-only")
    with app.app_context():
        assert db.session.get(Project,first["project"]).owner==api(base,admin)["company"]["administrator"]
        assert all(result["code"] not in str(r.data) for r in ControlRecord.query.all())
