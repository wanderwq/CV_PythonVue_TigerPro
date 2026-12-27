"""The customer home must neither grant access nor create an extra project."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from flask import Flask, g
from flask_jwt_extended import create_access_token

from extensions import db, jwt
from models.project import Project, ControlRecord, Activity, BuildRun, FleetJob
from services import account_preview, customer_workspace, tenant_scope


def api_module(name):
    spec = importlib.util.spec_from_file_location(
        f"workspace_{name}", Path(__file__).parent / "routes" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def customer(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///" + str(tmp_path / "test.db"),
        JWT_SECRET_KEY="test-only" * 5, EDGE_PREVIEW_WRITES=True,
        EDGE_P4_PREVIEW=True, EDGE_P6_PREVIEW=True, EDGE_V4_PREVIEW=True,
        SELF_REGISTRATION=False,
    )
    db.init_app(app)
    jwt.init_app(app)
    routes = api_module("projects")
    app.register_blueprint(routes.project_bp)
    app.register_blueprint(api_module("auth").auth_bp)
    user = SimpleNamespace(id=23, is_admin=False, org=5, until=110,
                           perms={"ai:edge:list","ai:training:list","ai:training:add"})
    for module in (routes, customer_workspace, account_preview):
        monkeypatch.setattr(module, "current_context", lambda u: u.org)
    for module in (customer_workspace, account_preview, __import__("security")):
        monkeypatch.setattr(module, "has_perm", lambda u, perm: perm in u.perms)
    monkeypatch.setattr(account_preview, "active_org", lambda org: org in (5, 6))
    monkeypatch.setattr(account_preview, "call", lambda scope: dict(
        Until=user.until, Now=100, History=[], Codes=[{"private": 1}]))
    monkeypatch.setattr(tenant_scope, "bind", lambda u: None)

    @app.before_request
    def identity():
        g.current_user = user

    with app.app_context():
        db.create_all()
        token = create_access_token(identity="23")

    def visit(org=5, **data):
        return app.test_client().post(f"/api/ai/projects/accounts/{org}/workspace",
                                     headers={"Authorization": f"Bearer {token}"}, json=data)

    yield app, user, visit
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_workspace_first_visit(customer):
    app, user, visit = customer
    assert visit(6).status_code == 403
    user.is_admin = True
    assert visit().status_code == 403
    user.is_admin = False
    for until in (0, 100):
        user.until = until
        assert not visit().json["data"]["active"]
    user.until = 110
    app.config["EDGE_PREVIEW_WRITES"] = False
    assert visit().json["data"]["unavailable"] == "no-project"
    app.config["EDGE_PREVIEW_WRITES"] = True
    user.perms.remove("ai:training:add")
    assert visit().json["data"]["unavailable"] == "no-project"
    user.perms.add("ai:training:add")
    response = visit(owner=101, orgId=6, name="Unexpected").json
    assert len(response["data"]["projects"]) == 1
    assert visit().json == response
    with app.app_context():
        p = Project.query.one()
        assert (p.name,p.org,p.owner,p.owner_ref,p.members) == ("默认项目",5,23,"user:23",[])
        assert Activity.query.one().project == p.id
        assert ControlRecord.query.one().data["project"] == p.id
    user.id = 24
    unavailable = visit().json["data"]
    assert unavailable["unavailable"] == "no-access" and unavailable["projects"] == []
    user.perms.remove("ai:edge:list")
    assert visit().status_code == 403
    with app.app_context():
        assert Project.query.count() == 1


def test_workspace_concurrent_first_visit(customer, monkeypatch):
    app, _, visit = customer
    gate = Barrier(4, timeout=10)

    def sync_first_query(*args, **kwargs):
        # All four clients read activation before any is allowed to create.
        gate.wait()
        return dict(Until=110, Now=100)

    monkeypatch.setattr(account_preview, "customer_state", sync_first_query)
    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(lambda i: visit(), range(4)))
    assert all(r.status_code == 200 and r.json == responses[0].json for r in responses)
    with app.app_context():
        assert Project.query.count() == ControlRecord.query.count() == Activity.query.count() == 1


def test_workspace_separates_counts_and_handles_ledger_outage(customer, monkeypatch):
    app, _, visit = customer
    with app.app_context():
        db.session.add_all([
            Project(id=1, owner=3, name="Hidden", org=5),
            Project(id=2, owner=3, name="Member", org=5, members=[23]),
            Project(id=3, owner=23, name="Other org", org=6),
            BuildRun(org=5, project=1, author=3, plan={}),
            BuildRun(org=5, project=2, author=3, plan={}, state="compile_failed"),
            FleetJob(id="1", project=2, device="1", author=3, op="deploy", seq=1,
                     created=90, due=0, state="offline", detail={})])
        db.session.commit()
    data = visit().json["data"]
    assert data["projects"] == [dict(id=2, name="Member", manage=False, orders=1,
                                     builds=1, running=0, failed=1)]
    assert "Codes" not in data

    def unavailable(_scope):
        raise OSError("offline")
    monkeypatch.setattr(account_preview, "call", unavailable)
    assert visit().status_code == 503


def test_closed_registration(customer):
    app, _, _ = customer
    client = app.test_client()
    assert not client.get("/api/auth/registration").json["data"]["enabled"]
    assert client.post("/api/auth/register", json={}).status_code == 403
    app.config["SELF_REGISTRATION"] = True
    assert client.get("/api/auth/registration").json["data"]["enabled"]
    assert client.post("/api/auth/register", json={}).status_code == 400


def test_delivery_only_bootstrap_does_not_grant_training_or_extra_projects(customer):
    app, user, visit = customer
    user.perms = {"ai:edge:list", "ai:edge:deliver"}
    user.until = 0
    assert visit().json["data"]["projects"] == []
    user.until = 110
    data = visit().json["data"]
    assert data["projects"][0]["manage"]
    assert visit().json["data"] == data
    assert user.perms == {"ai:edge:list", "ai:edge:deliver"}
    with app.app_context():
        assert Project.query.one().owner == user.id
        token = create_access_token(identity=str(user.id))
    assert app.test_client().post("/api/ai/projects", headers={"Authorization": "Bearer " + token},
                                  json={"name":"Other"}).status_code == 403
    user.id = 42
    assert visit().json["data"]["unavailable"] == "no-access"
    with app.app_context():
        assert Project.query.count() == 1


def test_customer_usage_keeps_hidden_projects_private(customer, monkeypatch, tmp_path):
    from models.training import TrainingJob, TrainingUsage
    from services import billing
    app, user, _ = customer
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "bucket")
    monkeypatch.setattr(billing, "has_perm", lambda u, p: p in u.perms)
    with app.app_context():
        token = create_access_token(identity="23")
        db.session.add_all([
            Project(id=1, name="Visible", org=5, owner=user.id),
            Project(id=2, name="Hidden", org=5, owner=7),
            Project(id=3, name="Outside", org=6, owner=user.id),
            TrainingJob(id=1, job_name="Visible training", work_org=5, status="done", hyperparams='{"projectId":1}'),
            TrainingJob(id=2, job_name="Hidden training", work_org=5, status="done", hyperparams='{"projectId":2}'),
            TrainingUsage(org=5, job=1, cards=2, milliseconds=3600000),
            TrainingUsage(org=5, job=2, cards=3, milliseconds=3600000)])
        for i in (1, 2):
            root = tmp_path / "bucket" / "training" / "weights" / str(i)
            root.mkdir(parents=True)
            (root / "asset").write_bytes(b"sample")
            order = dict(Project=i, Org=5, Action="deploy", App=dict(
                ID="alpha", Name=f"source-{i}", Version=2, Streams=3, Models=["shared","one-new","one-new"]))
            db.session.add(FleetJob(id=f"order-{i}", device="box", project=i, author=7, op="deploy",
                                    seq=1, created=100, due=0, state="offline",
                                    detail=dict(order=order, private="Hidden detail")))
        db.session.commit()

    client = app.test_client()

    def get(path):
        return client.get("/api/ai/projects/accounts/" + path, headers={"Authorization":"Bearer " + token})

    calls = []

    def state(order):
        calls.append(order["Project"])
        assert order["Project"] in [0, 1]
        installed = dict(ID="alpha", Name="A", Version=1, Streams=2, Models=["shared"])
        box = dict(Project=1, ID="box", Name="Box 1", Group="West", Apps={"alpha":installed},
                   Cameras={"private":"Hidden URL"}, Tasks={"private":"Hidden settings"})
        return dict(Revision=4, Until=120, Now=99, History=[], Boxes=[box] if order["Project"] else [],
                    Refs={"shared":2, "HiddenModel":1}, Codes=[dict(Suffix="Hidden suffix")])

    monkeypatch.setattr(account_preview, "call", state)
    response = get("5/0")
    assert response.status_code == 200
    account = response.json["data"]
    assert "Hidden" not in response.get_data(as_text=True)
    assert account["Hours"] == 5 and account["Trained"] == 2 and account["StorageBytes"] == 12
    assert len(account["UsageRecords"]) == len(account["TrainingDetails"]) == 1
    assert account["StorageDetails"] == [{"project":"Visible", "name":"Visible training",
                                           "bytes":6, "kind":"Weights"}]
    for kind in ("Hours", "Trained", "GB", "Models", "Streams"):
        result = get("5/usage/" + kind + "?size=1")
        assert result.status_code == 200 and "Hidden" not in result.get_data(as_text=True)
        assert result.json["data"]["total"] == 1 and len(result.json["data"]["rows"]) == 1
        assert get("5/usage/" + kind + "?size=1&page=2").json["data"]["rows"] == []
        assert get("5/usage/" + kind + "?search=Hidden").json["data"]["total"] == 0
    assert get("5/usage/Models?search=order-1").json["data"]["rows"][0]["app"] == "source-1"
    assert get("5/usage/Trained").json["data"]["rows"][0]["projectId"] == 1
    assert get("5/usage/Trained?size=101").status_code == 400
    assert get("6/usage/Devices").status_code == 403
    user.perms.remove("ai:training:list")
    assert get("5/usage/Hours").json["data"]["rows"] == []
    account = get("5/0").json["data"]
    assert account["TrainingDetails"] == account["UsageRecords"] == account["StorageDetails"] == []
    assert get("5/1").json["data"]["ModelRefs"] == {"shared": 2}
    assert get("5/2").status_code == get("6/occupancy?revision=4").status_code == 403
    assert get("5/occupancy?revision=3").status_code == 409
    assert get("5/occupancy").status_code == 400
    result = get("5/occupancy?revision=4")
    assert result.status_code == 200
    assert not any(word in result.get_data(as_text=True) for word in ["Hidden", "order-2", "source-2"])
    rows = result.json["data"]
    assert len(rows["orders"]) == len(rows["devices"]) == len(rows["models"]) == 1
    assert rows["orders"][0]["streams"] == 1 and rows["orders"][0]["models"] == ["one-new"]
    assert rows["models"][0]["total"] == 2 and len(rows["models"][0]["uses"]) == 1
    assert set(calls) == {0, 1}


def test_mixed_release_scope_and_revision(customer, monkeypatch):
    from services import composition as mix, publications, resource_hub
    app, user, _ = customer
    app.config["EDGE_P5_PREVIEW"] = True
    user.perms.update({"ai:pipeline:query", "ai:pipeline:edit", "ai:edge:deliver"})
    monkeypatch.setattr(mix, "has_perm", lambda u, p: p in u.perms)
    monkeypatch.setattr(resource_hub, "platform", lambda: user.is_admin)
    with app.app_context():
        token = create_access_token(identity="23")
        db.session.add_all([Project(id=i, org=5, owner=user.id, name="P"+str(i)) for i in (1, 2)])
        db.session.commit()
    client = app.test_client()
    def send(url, method="GET", **kw):
        return client.open("/api/ai/projects/" + url, method=method, headers={"Authorization":"Bearer "+token}, **kw)
    pins = [mix.pin(publications.native_manifest(e)) for e in mix.ENGINES]
    recipe = dict(name="现场复核", question="有人员吗", components=pins)
    base = "1/compositions"
    assert send(base, "POST", json=dict(recipe, endpoint="external")).status_code == 400
    assert send(base, "POST", json=dict(recipe, components=pins[::-1])).status_code == 400
    app_id = send(base, "POST", json=recipe).json["data"]
    pending = send(base).json["data"]["rows"][0]
    review = base + "/" + app_id + "/review"
    body = dict(digest=pending["digest"], approve=True)
    assert send(review, "POST", json=body).status_code == 403
    assert send("2/compositions").json["data"]["rows"] == []
    with app.app_context():
        assert list(mix.catalog(5, 1)) == []
    user.is_admin, user.id = True, 31
    assert send(review, "POST", json=body).status_code == 200
    with app.app_context():
        entry, = list(mix.catalog(5, 1))
        assert not list(mix.catalog(5, 2)) and not list(mix.catalog(6, 1))
        manifest = publications.native_checked(entry)
        assert manifest["models"] == ["native-yolov5s", "native-sam3-detect", "native-Qwen3-VL-4B-Instruct"]
        assert len(manifest["components"]) == 4
        with pytest.raises(ValueError):
            publications.native_checked(dict(entry, Models=[]))
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (80, 60)).save(buf, "PNG")
    buf.seek(0)
    url = "1/app-example/" + app_id + "/1"
    assert send(url,"PUT",data=dict(image=(buf,"demo.png"),approved="yes",caption="测试场景")).status_code == 200
    assert send(url.replace("1/app-", "2/app-")).status_code == 403
    user.is_admin, user.id = False, 23
    assert send(url).json["data"]["example"]["caption"] == "测试场景"
    assert send(url, "DELETE").status_code == 403
    user.perms.remove("ai:edge:deliver")
    assert send(url).status_code == 403
