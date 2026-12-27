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
    for module in (customer_workspace, __import__("security")):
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
