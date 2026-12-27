"""No production application factory, databases, network or workers."""
import importlib.util
from io import BytesIO
from pathlib import Path
import sys

from flask import Flask
from flask_jwt_extended import create_access_token
import pytest

from extensions import db, jwt
from models import Dept, User, Role, Menu
from models.ai_model import AiModel
from models.camera import Camera
from models.organization import OrgMembership, OrgGrant
from models.open_job import OpenJob
from models.project import Project
from models.pipeline import AiPipeline, AiPipelineVersion
from models.training import TrainingDataset, TrainingJob
from services import admin_jobs, tenant_scope
from schema_migrations import migrate_schema
from security import permission_required


@pytest.fixture
def tenants(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", JWT_SECRET_KEY="fixture-" * 6,
                      JWT_QUERY_STRING_NAME="jwt", VIDEO_ALLOWED_EXT={".mp4"}, CAMERA_FOLDER=str(tmp_path / "cameras"),
                      UPLOAD_FOLDER=str(tmp_path), OUTPUT_FOLDER=str(tmp_path / "outputs"), TESTING=True)
    db.init_app(app)
    jwt.init_app(app)
    for name in ("projects", "training", "ai_model", "pipeline", "camera"):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / f"routes/{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setitem(sys.modules, "routes." + name, module)
        app.register_blueprint(getattr(module, "project_bp" if name == "projects" else name + "_bp"))
    # Both identities have identical functional rights. Actual memberships must still isolate them.


    @app.get("/inventory")
    @permission_required("ai:training:list")
    def inventory():
        return dict(models=AiModel.query.count(), cameras=Camera.query.count(),
                    versions=[v.id for v in AiPipelineVersion.query.all()],
                    queue=admin_jobs.state(sample_id))

    monkeypatch.setattr(admin_jobs.job_store, "_cache", {})
    with app.app_context():
        db.create_all()
        migrate_schema(db)
        migrate_schema(db)
        for i in (10, 20):
            db.session.add_all([Dept(id=i, dept_name=f"Org {i}"),
                                User(id=i, username=str(i), password_hash="-", org_auth_migrated=True),
                                OrgMembership(user_id=i, org_id=i),
                                Project(id=i, name=str(i), org=i, owner=i, members=[]),
                                TrainingDataset(id=i, name=str(i), work_org=i),
                                TrainingJob(id=i, job_name=str(i), work_org=i),
                                AiPipeline(id=i, name=str(i), work_org=i),
                                AiPipelineVersion(id=i, pipeline_id=i, version=1),
                                AiModel(id=i, model_name=str(i), work_org=i),
                                Camera(id=i, name=str(i), work_org=i)])
        db.session.add_all([OrgMembership(user_id=10, org_id=20), AiModel(model_name="unassigned")])
        db.session.flush()
        role = Role(role_name="项目成员", role_key="member", menus=[
            Menu(menu_name=perm, perms=perm) for perm in ("ai:model:*", "ai:training:*", "camera:*")])
        for m in OrgMembership.query.all():
            db.session.add(OrgGrant(membership=m, role=role, scope_anchor_org_id=m.org_id, granted_by=m.user_id, source_ref=str(m.id)))
        db.session.commit()
        with tenant_scope.worker_scope(10):
            sample_id = admin_jobs.enqueue("admin:training-run", args=[10])
        assert db.session.get(OpenJob, sample_id).meta()["workOrg"] == 10

        def headers(uid, oid):
            return {"Authorization":"Bearer " + create_access_token(identity=str(uid)),
                    "X-Org-Id":str(oid)}
        a, b, switched, forged = headers(10,10), headers(20,20), headers(10,20), headers(20,10)
    return app.test_client(), a, b, switched, forged


def test_asset_boundary(tenants):
    client, a, b, switched, forged = tenants
    assert client.get("/inventory", headers=forged).status_code == 403
    for headers, own, other in ((a,10,20),(b,20,10),(switched,20,10),(a,10,20)):
        data = client.get("/inventory", headers=headers).get_json()
        assert data["models"] == data["cameras"] == 1
        assert data["versions"] == [own]
        assert bool(data["queue"]) == (own == 10)
        for url in ("training/datasets", "training/jobs", "model"):
            rows = client.get("/api/ai/" + url, headers=headers).get_json()["data"]["rows"]
            assert [r["id"] for r in rows] == [own]
            assert client.get(f"/api/ai/{url}/{other}", headers=headers).status_code == 404
        for suffix in ("logs", "artifact/results.png"):
            assert client.get(f"/api/ai/training/jobs/{other}/{suffix}", headers=headers).status_code == 404
        assert client.get(f"/api/ai/projects/{other}", headers=headers).status_code == 403
    assert client.put("/api/ai/projects/10/members", headers=a, json={"members":[20]}).status_code == 403


def test_new_rows_and_worker_reset(tenants):
    client, a, b, *_ = tenants
    r = client.post("/api/ai/training/datasets", headers=a, json={"name":"draft","classNames":["x"]})
    assert r.status_code == 200, r.data
    did = r.get_json()["data"]["id"]
    with client.application.app_context():
        with tenant_scope.worker_scope(20):
            assert TrainingDataset.query.filter_by(id=did).first() is None
        assert tenant_scope.current() is None
        assert db.session.get(TrainingDataset, did).work_org == 10
    assert client.get(f"/api/ai/training/datasets/{did}", headers=b).status_code == 404


def test_output_files_and_revocation(tenants):
    client, a, b, switched, _ = tenants
    folder = Path(client.application.config["OUTPUT_FOLDER"]) / "organizations" / "10"
    folder.mkdir(parents=True)
    (folder / "clip.mp4").write_bytes(b"tenant 10")
    url = "/api/ai/model/output/clip.mp4"
    assert client.get(url, headers=a).data == b"tenant 10"
    for h in (b, switched):
        assert client.get(url, headers=h).status_code == 404
    with client.application.app_context():
        grant = OrgGrant.query.join(OrgMembership).filter(
            OrgMembership.user_id == 10, OrgMembership.org_id == 10).one()
        grant.status = "1"
        db.session.commit()
    assert client.get(url, headers=a).status_code == 403
    assert client.get("/inventory", headers=switched).status_code == 200


def test_camera_upload_and_media_identity(tenants):
    client, a, b, switched, _ = tenants
    token = a["Authorization"].split()[1]
    # Hidden cameras must fail before probing any media.
    assert client.get("/api/camera/10/stream", query_string={"jwt":token,"workOrg":20}).status_code == 404
    assert client.get("/api/camera/10/stream", query_string={"jwt":token,"workOrg":99}).status_code == 403
    upload = client.post("/api/camera/upload", headers=a, data={"file":(BytesIO(b"demo"),"cam.mp4")})
    path = upload.get_json()["data"]["filePath"]
    assert path.startswith("cameras/organizations/10/")
    for h in (b, switched):
        r = client.post("/api/camera", headers=h, json={"name":"bad","sourceType":"file","source":path})
        assert r.status_code == 400
    client.post("/api/camera/batch-delete", headers=b, json={"ids":[10]})
    assert client.get("/api/camera/10", headers=a).status_code == 200


def test_member_options_and_updates_share_the_same_scope(tenants):
    client, a, b, switched, _ = tenants
    path = "/api/ai/projects/20/"
    assert client.get(path + "member-options", headers=a).status_code == 403
    assert client.get(path + "member-options", headers=switched).status_code == 403
    choices = client.get(path + "member-options", headers=b).get_json()["data"]
    assert [u["id"] for u in choices] == [10]
    assert client.put(path + "members", headers=b, json={"members":[10]}).status_code == 200
    assert client.get(path.rstrip("/"), headers=switched).status_code == 200
    assert client.get(path.rstrip("/"), headers=a).status_code == 403


def test_extension_records_and_session_registry(tenants, monkeypatch):
    from types import SimpleNamespace
    from threading import Thread
    from services import mtmc_engine
    from models.mtmc import MtmcSearchJob
    from models.face import FacePerson
    from models.alert import AlertEvent

    client = tenants[0]
    shell = SimpleNamespace(work_org=10, to_dict=lambda: {"id":"demo"})
    monkeypatch.setattr(mtmc_engine, "_sessions", {"demo": shell})
    results = []

    def read():
        with client.application.app_context():
            results.append((tenant_scope.current(), FacePerson.query.count(),
                            MtmcSearchJob.query.count(), AlertEvent.query.count(),
                            mtmc_engine.list_sessions()))

    with tenant_scope.worker_scope(10), client.application.app_context():
        db.session.add_all([FacePerson(name="sample"), AlertEvent(title="demo"),
                            MtmcSearchJob(id="test", job_type="test")])
        db.session.commit()
        target = tenant_scope.scoped_target(read)
    with tenant_scope.worker_scope(20):
        assert mtmc_engine.get_session("demo") is None
        assert mtmc_engine.stop_session_status("demo")["status"] == "not_found"
        read()
    thread = Thread(target=target)
    thread.start()
    thread.join(timeout=10)
    assert results == [(20, 0, 0, 0, []), (10, 1, 1, 1, [{"id":"demo"}])]
    assert tenant_scope.current() is None


def test_mapping_covers_scoped_models(tenants):
    from asset_inventory import ASSETS
    from models.org_asset import OrgAsset
    expected = {c.__tablename__ for c in OrgAsset.__subclasses__()}
    assert set(ASSETS) == expected | {"ai_project"}


def test_catalog_is_opt_in_and_read_only_even_with_model_edit_rights(tenants):
    client, a, b, switched, _ = tenants
    root = "/api/ai/model"
    with client.application.app_context():
        db.session.add_all([
            AiModel(id=101, model_name="published", public_base=True, source_url="kyeeai"),
            AiModel(id=102, model_name="disabled", public_base=True, status="1"),
            AiModel(id=103, model_name="unreviewed", source_url="kyeeai"),
        ])
        db.session.commit()
    for h, own in ((a, 10), (b, 20), (switched, 20)):
        rows = client.get(root, headers=h).get_json()["data"]["rows"]
        assert {row["id"] for row in rows} == {own,101}
        assert next(row for row in rows if row["id"] == 101)["catalogReadOnly"]
        for path in ("/101/download", "/101/versions"):
            assert client.get(root+path, headers=h).status_code == 403
        assert client.delete(root+"/101", headers=h).status_code == 403
        assert client.put(root+"/101", headers=h, json={"status":"1"}).status_code == 403
        assert client.post(root+"/batch-delete", headers=h, json={"ids":[101]}).status_code == 403
        assert client.get(root+"/102", headers=h).status_code == 404
    r = client.post(root, headers=a,json={"modelName":"untrusted","sourceUrl":"kyeeai","publicBase":True})
    assert r.status_code == 201 and not r.json["data"]["publicBase"]
    assert client.get(root+"/"+str(r.json["data"]["id"]),headers=b).status_code == 404
    with client.application.app_context():
        role = Role.query.filter_by(role_key="member").one()
        role.menus = [m for m in role.menus if m.perms != "ai:model:*"]
        db.session.commit()
    assert client.get(root, headers=a).status_code == 403
    assert client.get("/inventory", headers=a).json["models"] == 2


def test_edge_outbox_permissions_reconciliation_and_tenant_boundary(tenants, monkeypatch):
    from services import edge_preview as edge
    from models.project import Activity

    client, a, b, switched, forged = tenants
    url = "/api/ai/projects/10/edge/"
    state = url + "devices"
    write = url + "license-requests"
    body = dict(action="register", request="c" * 32, revision=1, group="测试", name="模拟")
    assert client.get(state, headers=a).status_code == 403

    def add_perm(action):
        with client.application.app_context():
            role = Role.query.filter_by(role_key="member").one()
            role.menus.append(Menu(menu_name=action, perms="ai:edge:" + action))
            db.session.commit()

    add_perm("list")
    client.application.config["EDGE_PREVIEW_WRITES"] = True
    assert client.post(write, headers=a, json=body).status_code == 403
    add_perm("manage")
    for h in [b, switched, forged]:
        assert client.get(state, headers=h).status_code == 403
        assert client.post(write, headers=h, json=body).status_code == 403
    assert client.post(write, headers=a, json=dict(body, org=20)).status_code == 400
    assert client.post(write, headers=a, json=dict(body, revision=True)).status_code == 400
    assert client.post(write, headers=a, json=dict(body, action="grant")).status_code == 403
    calls = []

    def exchange(payload):
        assert payload["actor"] == payload["project"] == payload["org"] == 10
        if payload["action"] == "state":
            return {"preview": True}
        if payload["action"] == "lookup":
            return {"found": payload["request"] in calls}
        calls.append(payload["request"])
        raise OSError("timeout after service commit")

    monkeypatch.setattr(edge, "exchange", exchange)
    assert client.post(write, headers=a, json=body).status_code == 503
    assert client.get(state, headers=a).json["data"]["pending"] == [body]
    for _ in range(2):
        assert client.post(write, headers=a, json=body).status_code == 200
    assert client.post(write, headers=a, json=dict(body, name="different")).status_code == 409
    assert client.get(state, headers=a).json["data"]["pending"] == []
    assert calls == [body["request"]]
    with client.application.app_context():
        assert edge.EdgeRequest.query.one().status == "accepted"
        assert Activity.query.filter_by(project=10, author=10).count() == 1


def test_v4_customer_scope_and_server_dependencies(tenants, monkeypatch):
    from services import account_preview as v4
    client, a, b, switched, forged = tenants
    client.application.config.update(EDGE_V4_PREVIEW=True, EDGE_PREVIEW_WRITES=True)
    path = "/api/ai/projects/accounts"
    with client.application.app_context():
        role = Role.query.filter_by(role_key="member").one()
        for p in ("list", "activate", "deliver", "issue"):
            role.menus.append(Menu(menu_name=p, perms="ai:edge:" + p))
        db.session.commit()
    assert [c["id"] for c in client.get(path, headers=a).json["data"]["customers"]] == [10]
    url = path + "/10/10"
    for h in (b, switched, forged):
        assert client.get(url, headers=h).status_code == 403
    assert client.get(path + "/10/20", headers=a).status_code == 403
    calls = []

    def exchange(payload):
        calls.append(payload)
        return {"Pending": [], "History": [], "Codes": [], "Refs": {}, "Revision": 1}

    monkeypatch.setattr(v4, "call", exchange)
    assert "Codes" not in client.get(url, headers=a).json["data"]
    body = dict(Action="deploy", Request="a" * 32, Revision=1, Device="box", Offline=False,
                App={"ID": "sample-A", "Version": 1, "Streams": 4})
    before = len(calls)
    for op in ("deploy", "estimate", "batch", "terminal", "file", "camera", "start", "stop", "task"):
        assert client.post(url, json=dict(body, Action=op), headers=a).status_code == 403
    assert len(calls) == before
    with client.application.app_context():
        assert db.session.get(v4.EdgeRequest, body["Request"]) is None
    # Shared validation is still used by the real fleet. Keep the dependency
    # and forged-field coverage independent of the now-admin-only HTTP path.
    with client.application.test_request_context():
        user = type("Operator", (), {"is_admin": False})()
        with monkeypatch.context() as m:
            m.setattr(v4, "current_user", lambda: user)
            m.setattr(v4, "has_perm", lambda u, key: key == "ai:edge:deliver")
            scope = dict(Org=10, Project=10, Actor=10)
            with pytest.raises(ValueError):
                v4.validated(dict(body, Org=20), scope)
            with pytest.raises(ValueError):
                v4.validated(dict(body, App=dict(body["App"], Models=[])), scope)
            for offline in (True, False):
                row = v4.validated(dict(body, Offline=offline), scope)
                assert row["App"]["Models"] == ["安全帽", "吸烟"]
                assert row["Org"] == row["Project"] == row["Actor"] == 10
    assert client.post(path + "/10/0", json=dict(body, Action="issue"), headers=a).status_code == 403
    coupon = dict(Action="activate", Code="secret-fixture", Request="e"*32, Revision=1)
    assert client.post(path + "/10/0", json=coupon, headers=a).status_code == 200
    with client.application.app_context():
        assert "secret-fixture" not in str(db.session.get(v4.EdgeRequest, coupon["Request"]).payload)


def test_v4_model_identity(tenants):
    from models.project import Release
    from services.account_preview import model_identity
    with tenants[0].application.app_context():
        def asset(i, project, family, version, source, **info):
            r = Release(id=i, project=project, family=family, version=version, source=source,
                        info=info, parent=info.get("origin"), kind="model", digest=str(i), folder=str(i))
            db.session.add(r)
            db.session.flush()
            return r

        base = asset(1001, 10, "同名", 1, 2, modelKey="a")
        upgrade = asset(1002, 10, "同名", 2, 3, modelKey="b")
        copy = asset(1003, 20, "副本", 1, None, origin=1002)
        repeat = asset(1004, 20, "另一名称", 1, 2, modelKey="a")
        separate = asset(1005, 20, "同名", 1, 2, job=2)
        assert len({model_identity(v) for v in (base, upgrade, copy, repeat)}) == 1
        assert model_identity(separate) != model_identity(base)


def test_v4_upload_quota_and_training(tenants, monkeypatch):
    import zipfile
    from services import account_preview as account, customer_limits
    client, a, b, *_ = tenants
    client.application.config["EDGE_V4_PREVIEW"] = True
    state = dict(Now=1, Until=0, Limits=dict(GB=1, Hours=1))
    monkeypatch.setattr(account, "call", lambda op: state if op["Org"] == 10 else None)
    monkeypatch.setattr(customer_limits, "GB", 1000)
    prefix = "/api/ai/training/datasets"
    did = client.post(prefix, headers=a, json={"name": "quota"}).json["data"]["id"]
    folder = Path(client.application.config["UPLOAD_FOLDER"]) / "datasets" / str(did) / "raw"

    def upload(blob, name="a.jpg", headers=a):
        return client.post(f"{prefix}/{did}/upload", headers=headers, data={"file": (BytesIO(blob), name)})

    assert upload(b"bad").status_code == 400
    assert upload(b"bad", headers=b).status_code == 404
    assert not (folder / "a.jpg").exists()
    state["Until"] = 2
    state["Limits"]["GB"] = 0
    assert upload(b"x").status_code == 400
    state["Limits"]["GB"] = 1
    assert upload(b"a" * 900).status_code == 200
    assert upload(b"b" * 1000).status_code == 200
    assert upload(b"c" * 1001).status_code == 400
    assert (folder / "a.jpg").read_bytes() == b"b" * 1000
    assert upload(b"c" * 200).status_code == 200
    z = BytesIO()
    with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("images/b.jpg", b"c" * 750)
    assert upload(z.getvalue(), "archive.zip").status_code == 400
    assert not (folder / "archive.zip").exists()
    assert not (folder / "images/b.jpg").exists()
    state["Limits"]["GB"] = -1
    assert upload(z.getvalue(), "archive.zip").status_code == 200
    with client.application.app_context():
        db.session.get(TrainingJob, 10).owner_ref = "user:10"
        db.session.commit()
        usage = account.usage(10)
        assert usage["StorageBytes"] == 950 + len(z.getvalue())
        assert usage["StorageBreakdown"]["Datasets"] == usage["StorageBytes"]
        assert account.usage(20)["StorageBytes"] == 0
    state["Until"] = 1
    for action in ("start", "resume"):
        assert client.post(f"/api/ai/training/jobs/10/{action}", headers=a).status_code == 409


def test_v4_meter_records_actual_cards_and_keeps_history(tenants, monkeypatch):
    from services import training_meter as tm, customer_limits, account_preview
    client = tenants[0]
    client.application.config["EDGE_V4_PREVIEW"] = True
    limits = {"Hours": 3}
    clock = [0]
    monkeypatch.setattr(customer_limits, "entitlement", lambda org, actor: limits)
    monkeypatch.setattr(tm.time, "monotonic_ns", lambda: clock[0])
    hour = 3600 * 10**9
    with client.application.app_context():
        job = db.session.get(TrainingJob, 10)
        job.owner_ref = "user:10"
        db.session.commit()
        meter = tm.TrainingMeter(job)
        clock[0] += hour
        meter.start("cpu")
        meter.tick(final=True)
        assert tm.total_ms(db.session, 10) == 0
        meter.start("cuda:0", cards=2)
        clock[0] += hour
        meter.tick()
        meter.tick(final=True)
        meter.tick(final=True)
        assert account_preview.usage(10)["Hours"] == 2
        resume = tm.TrainingMeter(job)
        clock[0] += hour
        resume.start("cuda:1")
        clock[0] += hour
        with pytest.raises(RuntimeError):
            resume.tick()
        resume.tick(final=True)
        with pytest.raises(customer_limits.LimitError):
            tm.TrainingMeter(job).start("cuda")
        db.session.delete(job)
        db.session.commit()
        assert account_preview.usage(10)["Hours"] == 3
        assert account_preview.usage(20)["Hours"] == 0


def test_v4_batch_input_and_audit(tenants, monkeypatch):
    from services import account_preview as v4
    client, a, b, *_ = tenants
    client.application.config.update(EDGE_V4_PREVIEW=True, EDGE_PREVIEW_WRITES=True)
    with client.application.app_context():
        role = Role.query.filter_by(role_key="member").one()
        for p in ("list", "deliver"):
            role.menus.append(Menu(menu_name=p, perms="ai:edge:" + p))
        db.session.commit()
    calls = []

    def exchange(op):
        calls.append(op)
        return {"Count": 1}

    monkeypatch.setattr(v4, "call", exchange)
    url = "/api/ai/projects/accounts/10/10"
    target = dict(Device="x"*43, Streams=3)
    payload = dict(Action="batchEstimate", App={"ID": "sample-B", "Version": 1},
                   Request="a"*32, Revision=0, Targets=[target])
    assert client.post(url, json=payload, headers=b).status_code == 403
    assert client.post(url, json=payload, headers=a).status_code == 403
    assert client.post(url, json=dict(payload, Action="batch"), headers=a).status_code == 403
    # Simulation is restricted to the unscoped platform administrator.
    with client.application.app_context():
        db.session.add(User(id=1, username="platform-owner", password_hash="-"))
        db.session.commit()
        a = {"Authorization": "Bearer " + create_access_token(identity="1")}
    for invalid in ([], [target, target], [dict(target, Streams=True)], [dict(target, Streams=17)]):
        assert client.post(url, json=dict(payload, Targets=invalid), headers=a).status_code == 400
    assert client.post(url, json=dict(payload, App=dict(payload["App"], Models=[])), headers=a).status_code == 400
    assert calls == []
    assert client.post(url, json=payload, headers=a).status_code == 200
    assert calls[-1]["App"]["Models"] == ["吸烟", "跌倒"]
    with client.application.app_context():
        assert v4.EdgeRequest.query.count() == 0
    assert client.post(url, json=dict(payload, Action="batch"), headers=a).status_code == 200
    with client.application.app_context():
        assert v4.EdgeRequest.query.one().status == "accepted"


def resource_setup(tenants):
    client, a, b, *_ = tenants
    client.application.config.update(EDGE_V4_PREVIEW=True, EDGE_PREVIEW_WRITES=True)
    with client.application.app_context():
        db.session.add(User(id=1, username="platform-owner", password_hash="-"))
        member = Role.query.filter_by(role_key="member").one()
        for perm in ["ai:resource:*", "ai:edge:*"]:
            member.menus.append(Menu(menu_name=perm, perms=perm))
        db.session.commit()
        admin = {"Authorization":"Bearer " + create_access_token(identity="1")}
    return client, a, b, admin


def test_resource_hub_entitlements_and_scope(tenants, monkeypatch):
    from services import account_preview
    client, a, b, admin = resource_setup(tenants)
    path = "/api/ai/projects/resources"
    payload = dict(source="data:lamp", target=10, customer=10, rights=["use"], days=5)
    assert client.post(path+"/send", headers=a, json=payload).status_code == 403
    assert client.post(path+"/send", headers=admin, json=dict(payload, customer=20)).status_code == 403
    send = client.post(path+"/send", headers=admin, json=payload)
    assert send.status_code == 200
    data = send.json["data"]
    assert len(data["quality"]) == 8 and not data["quality"]["分散度"]
    assert len(client.get(path, headers=a).json["data"]["deliveries"]) == 1
    assert not client.get(path, headers=b).json["data"]["deliveries"]
    asset = data["asset"]
    prefix = "/api/ai/projects/10"
    assert client.get(f"{prefix}/download/{asset}",headers=a).status_code == 403
    assert client.post(prefix+"/jobs",headers=a,json={"snapshotId":asset}).status_code == 403
    assert client.post(f"{prefix}/fork/{asset}",headers=a).status_code == 403
    assert client.post(f"{path}/{data['id']}/revoke",headers=admin).status_code == 200
    assert client.get(prefix,headers=a).json["data"]["assets"] == []
    assert client.post(path+"/send",headers=admin,json=dict(payload,members=[-1])).status_code==400
    again = dict(payload, rights=["use","train","download"],members=[10])
    assert client.post(path+"/send",headers=admin,json=again).status_code == 200
    assert client.get(f"{prefix}/download/{asset}",headers=a).status_code == 200
    assert client.post(prefix+"/jobs",headers=a,json={"snapshotId":asset}).status_code == 200
    monkeypatch.setattr(account_preview, "call", lambda op: {"History":[]})
    row = client.post(path+"/send",headers=admin,json=dict(payload,source="app:lamp",rights=["deploy"])).json["data"]
    assert "graph" not in row
    url = "/api/ai/projects/accounts/10/10"
    apps = client.get(url,headers=a).json["data"]["Apps"]
    received = next(v for v in apps if v.get("Policy"))
    assert received["Policy"]["Customer"] == 10
    assert "graph" not in received
    assert client.post(f"{path}/{row['id']}/revoke",headers=admin).status_code == 200
    assert not any(v.get("Policy") for v in client.get(url,headers=a).json["data"]["Apps"])


def test_resource_import_binding(tenants, monkeypatch):
    from services import resource_hub
    from models.project import Release, ImportReview
    client, a, b, admin = resource_setup(tenants)
    path = "/api/ai/projects/resources"
    url = path+"/10/imports"

    def submit():
        return client.post(url,headers=a,data={"name":"sample","file":(BytesIO(b"fixture"),"test.onnx")})

    result = submit().json["data"]
    assert result["status"] == "blocked"
    monkeypatch.setattr(resource_hub, "scan", lambda p: dict(ok=True))
    result = submit().json["data"]
    review = path+f"/imports/{result['id']}/decision"
    d = dict(approve=True,digest=result["digest"],note="reviewed")
    for user in [a,b]:
        assert client.post(review,headers=user,json=d).status_code == 403
    assert client.post(review,headers=admin,json=dict(d,digest="changed")).status_code == 400
    with client.application.app_context():
        assert Release.query.count() == 0
        original = resource_hub.quarantine() / db.session.get(ImportReview,result["id"]).blob
        original.write_bytes(b"changed")
    assert client.post(review,headers=admin,json=d).status_code == 400
    original.write_bytes(b"fixture")
    assert client.post(review,headers=admin,json=d).json["data"]["status"] == "approved"
    assert client.post(review,headers=admin,json=d).status_code == 400
    with client.application.app_context():
        assert Release.query.one().digest == result["digest"]


def test_p3_freeze_group_and_review(tenants, tmp_path):
    from services import releases, annotation_reviews
    client, a, _, _ = resource_setup(tenants)
    with client.application.app_context():
        ds = db.session.get(TrainingDataset, 10)
        ds.status, ds.owner_ref = "ready", "user:10"
        ds.set_class_list(["lamp"])
        ds.yaml_path = "datasets/10/built/data.yaml"
        db.session.commit()
        base = tmp_path/"datasets/10"
        for i, source in enumerate(["A", "B", "A", "B"]):
            split = "train" if i < 2 else "val"
            stem = f"{source}__{i}"
            img = base/"built/images"/split/(stem+".jpg")
            label = base/"built/labels"/split/(stem+".txt")
            img.parent.mkdir(parents=True, exist_ok=True)
            label.parent.mkdir(parents=True, exist_ok=True)
            img.write_bytes(bytes([i]))
            label.write_text("0 0.5 0.5 0.1 0.2")
        r = dict(version=0, priority=True, resolved=False, reason="复核")
        annotation_reviews.save_review(base,stem,img,r,"user:10")
    endpoint = "/api/ai/projects/10/data"
    body = dict(datasetId=10, groupSources=True)
    assert client.post(endpoint,json=body,headers=a).status_code == 400
    annotation_reviews.save_review(base,stem,img,dict(r,version=1,resolved=True),"user:10")
    result = client.post(endpoint,json=body,headers=a)
    assert result.status_code == 200
    info = result.json["data"]["info"]
    assert info["reviewers"] == ["user:10"]
    assert set(info["sourceGroups"].values()) == {"train","val"}
    assert info["counts"] == {"train":2,"val":2,"test":0}


def test_p4_admission_controls_and_revocation(tenants, monkeypatch):
    from services import account_preview, builds, p4_worker
    from models.project import BuildRun
    client, a, b, admin = resource_setup(tenants)
    path = "/api/ai/projects/10/builds"
    assert client.get(path, headers=a).status_code == 403
    client.application.config["EDGE_P4_PREVIEW"] = True
    url = "/api/ai/projects/resources"
    payload = dict(source="data:lamp", target=10, customer=10, rights=["use"], days=5)
    first = client.post(url+"/send", headers=admin, json=payload).json["data"]
    plan = dict(dataset=first["asset"], mode="expert", epochs=4)
    assert client.get(path, headers=b).status_code == 403
    assert client.post(path, headers=a, json=plan).status_code == 403
    client.post(f"{url}/{first['id']}/revoke", headers=admin)
    grant = client.post(url+"/send", headers=admin, json=dict(payload, rights=["use","train"])).json["data"]
    assert client.get(path, headers=a).json["data"]["datasets"][0]["counts"]["val"] == 1
    state = dict(Now=1, Until=1, Limits=dict(GB=-1, Hours=0))
    monkeypatch.setattr(account_preview,"call",lambda _: state)
    assert client.post(path, headers=a, json=plan).status_code == 400
    state["Until"] = 2
    state["Limits"]["GB"] = 0
    assert client.post(path, headers=a, json=plan).status_code == 400
    state["Limits"]["GB"] = 2
    for bad in (dict(batch=100),dict(size=640.0),dict(augmentation="oops"),dict(device="cuda"), dict(parent=999), dict(epochs=True), dict(optimizer="other"),
                dict(lr=0), dict(iou=1), dict(target="other"), dict(weights="unreviewed.pt")):
        assert client.post(path, headers=a, json=plan|bad).status_code == 400
    run = client.post(path,headers=a,json=plan).json["data"]
    assert run["state"]=="queued" and run["plan"]["device"]=="cpu"
    control = path+f"/{run['id']}/control"
    assert client.post(control, headers=b, json=dict(action="cancel")).status_code == 403
    assert client.post(control, headers=a, json=dict(action="resume")).status_code == 400
    assert client.post(control, headers=a, json=dict(action="cancel")).json["data"]["state"]=="cancelled"
    job = client.post(path,headers=a,json=plan).json["data"]["id"]
    with client.application.app_context():
        row = db.session.get(BuildRun,job)
        row.state = "training"
        db.session.commit()
    op = path+f"/{job}/control"
    assert client.post(op,headers=a,json=dict(action="pause")).json["data"]["command"]=="pause"
    assert client.post(op,headers=a,json=dict(action="pause")).status_code == 400
    client.post(f"{url}/{grant['id']}/revoke", headers=admin)
    with client.application.app_context():
        row = db.session.get(BuildRun,job)
        p4_worker.process(row)
        assert row.state=="failed" and not row.evidence
        (builds.folder(job)/"x").write_bytes(b"abc")
        usage = account_preview.usage(10)
        assert usage["Hours"]==0 and usage["StorageBreakdown"]["Runs"]==3
        assert account_preview.usage(20)["StorageBreakdown"]["Runs"]==0
    assert client.post(op,headers=a,json=dict(action="retry")).status_code == 403


def test_p4_metrics_and_evidence(tmp_path):
    from services.build_eval import summarize, comparable
    from services.p4_worker import verified
    import hashlib
    m = summarize([(.8,False),(.9,True),(.1,True)],2,.25)
    assert m["recall"]==.5 and m["ap"]==pytest.approx((51+50*2/3)/101)
    assert summarize([],0,.5)["ap"] is None
    assert summarize([],1,.5)["ap"]==0
    v = dict(data=dict(digest="a",classes=["A","B"]),iou=.45,confidence=.25)
    assert comparable(v)!=comparable(dict(v,confidence=.2))
    assert comparable(v)!=comparable(dict(v,data=dict(digest="a",classes=["B","A"])))
    assert comparable(v)!=comparable(dict(v,data=dict(digest="b",classes=["A","B"])))
    pt=tmp_path/"last.pt"
    pt.write_bytes(b"seed")
    digest = hashlib.sha256(b"seed").hexdigest()
    assert verified(pt,digest)==pt
    pt.write_bytes(b"changed")
    with pytest.raises(ValueError):
        verified(pt,digest)


def test_p4_chip_matches_onnx():
    from services.p4_worker import check_chip
    info = "bmodel version: B.2\nchip: BM1684X\ninput: images, [1, 3, 640, 640], float32, scale: 1\noutput: det, [1, 5, 8400], float32, scale: 1"
    evidence = dict(input=[1,3,640,640], output=[1,5,8400])
    assert check_chip(info,evidence)=="B.2"
    for bad in [info.replace("BM1684X","BM1684"),info.replace(", 5,",", 6,"),info*2+"\ninput: xyz",info.replace("float32","int8")]:
        with pytest.raises(ValueError):
            check_chip(bad,evidence)


def test_p5_publish_freeze_delivery_and_tamper(tenants, tmp_path, monkeypatch):
    from services import publications as pub, account_preview as account
    from models.project import BuildRun, AppPublication
    client, a, b, admin = resource_setup(tenants)
    client.application.config.update(EDGE_P5_PREVIEW=True,EDGE_P4_PREVIEW=True)
    with client.application.app_context():
        member=Role.query.filter_by(role_key="member").one()
        member.menus.append(Menu(menu_name="EVA",perms="ai:pipeline:*"))
        run = BuildRun(org=10,project=10,author=10,state="ready",plan={"data":{"classes":["灯"]}})
        db.session.add(run)
        db.session.flush()
        root = pub.builds.folder(run.id)
        root.mkdir(parents=True)
        chip = root/"det.bmodel"
        chip.write_bytes(b"test chip")
        path = tmp_path/"a.onnx"
        path.write_bytes(b"test")
        asset = pub.rel.publish_weight(10,10,path,"灯",None,{"classes":["灯"],"build":run.id})
        rid = asset.id
        run.evidence = dict(release=rid,version=1,onnx=asset.digest,chip="BM1684X",bmodel=pub.rel.sha(chip),
                            precision="FP16",decoder="yolo11-xywh",input=[1,3,640,640],output=[1,5,8400],compiler="fixture")
        db.session.commit()
    url = "/api/ai/projects/10/publications"
    assert client.get(url,headers=b).status_code==403
    projects = client.get("/api/ai/projects/publication-projects",headers=a).json["data"]
    assert [p["id"] for p in projects]==[10]
    v = client.post(url+"/indicator",headers=a,json=dict(name="指示灯",model=rid)).json["data"]
    prefix = url+f"/{v}"
    grant = dict(source=f"app:{v}",customer=20,target=20,rights=["deploy"],days=1)
    send = "/api/ai/projects/resources/send"
    assert client.post(send,headers=admin,json=grant).status_code==400
    check = lambda fields:client.post(prefix+"/check",headers=a,json=dict(fields=fields))
    assert check({}).status_code==400
    fields=pub.defaults()
    fields["Interval"]["Min"]=50
    assert check(fields).status_code==400
    fields=pub.defaults()
    check_data=check(fields).json["data"]
    assert not check_data["issues"]
    nodes = check_data["manifest"]["graph"]["nodes"]
    assert next(n for n in nodes if n["type"]=="detect.yolo")["config"]["releaseId"] == rid
    assert nodes[0]["config"]=={"camera":"task"}
    payload=dict(fields=fields,digest=check_data["digest"])
    fields["Confidence"]["Default"]=70
    assert client.post(prefix+"/publish",headers=a,json=payload).status_code==400
    fields["Confidence"]["Default"]=50
    assert client.post(prefix+"/publish",headers=b,json=payload).status_code==403
    assert client.post(prefix+"/review",headers=a,json=dict(payload,action="submit")).status_code==200
    assert client.post(prefix+"/publish",headers=a,json=payload).status_code==403
    assert client.post(prefix+"/review",headers=admin,json=dict(action="reject",note="请复核",digest=payload["digest"])).status_code==200
    assert client.post(prefix+"/publish",headers=admin,json=payload).status_code==400
    assert client.post(prefix+"/review",headers=a,json=dict(payload,action="submit")).status_code==200
    assert client.post(prefix+"/publish",headers=admin,json=payload).status_code==200
    assert client.post(prefix+"/publish",headers=a,json=payload).status_code==400
    assert client.post(send,headers=admin,json=grant).status_code==200
    monkeypatch.setattr(account,"call",lambda _: {"History":[]})
    def apps(org,headers):
        res=client.get(f"/api/ai/projects/accounts/{org}/{org}",headers=headers)
        return [app for app in res.json["data"]["Apps"] if app.get("Contract")]
    own=apps(10,a)[0]
    assert own["Contract"]["Digest"]==payload["digest"]
    assert apps(20,b)[0]["Policy"]["Customer"]==20
    received = client.get("/api/ai/projects/resources",headers=b).json["data"]["deliveries"][0]
    assert "graph" not in received
    with client.application.app_context():
        from types import SimpleNamespace
        graph=pub.indicator(10,rid)
        for idx in (1,2):
            graph["nodes"].append(dict(id=f"push{idx}",type="sink.webhook",config=dict(url="https://example.invalid")))
            graph["edges"].append(["event",f"push{idx}"])
        v2=SimpleNamespace(pipeline=SimpleNamespace(status="0",application=SimpleNamespace(chip="BM1684X")),
                           version=2,dag=lambda:graph)
        m,issues=pub.inspect_version(db.session.get(Project,10),v2,pub.defaults())
        assert not m and len(issues)==2 and all("SE7" in i for i in issues)
    with client.application.app_context():
        assert AppPublication.query.count()==1 and account.EdgeRequest.query.count()==0
    chip.write_bytes(b"changed")
    assert check(fields).json["data"]["issues"]
    assert not apps(10,a) and not apps(20,b)

def test_v46_scheduler_and_fields():
    from services import publications as pub, p4_worker
    gb=1024**3
    assert p4_worker.choose_gpu(["A","B"],[2*gb,8*gb])=="B"
    with pytest.raises(ValueError):
        p4_worker.choose_gpu(["A"],[gb])
    fields=pub.defaults()
    fields["Region"]["Options"]=fields["Region"]["Options"]+["polygon"]
    fields["Advanced"]={"Mode":{"Min":1,"Max":4,"Default":2,"Editable":True}}
    pub.validate_fields(fields)
    fields["Advanced"]["Mode"]["Max"]=5
    with pytest.raises(ValueError):
        pub.validate_fields(fields)


def test_native_manifest_logical_identity():
    from services.publications import native_catalog, native_checked
    import pytest
    apps = list(native_catalog())
    entries = [native_checked(a) for a in apps]
    assert len(set(a["Models"][0] for a in apps)) == 4
    assert [len(e["components"]) for e in entries] == [3, 3, 1, 0]
    assert entries[0]["components"][-1] == entries[1]["components"][-1]
    apps[0]["Contract"]["Digest"] = "0" * 64
    with pytest.raises(ValueError):
        native_checked(apps[0])


def test_native_transfer_binding_and_offsets(tmp_path,monkeypatch):
    import base64, hashlib, json, struct
    import pytest
    from types import SimpleNamespace
    from services import fleet
    monkeypatch.setattr(fleet,"TRUST",tmp_path)
    monkeypatch.setattr(fleet,"CHUNK",4)
    monkeypatch.setattr(fleet,"pack",lambda root,cert,obj:json.dumps(obj).encode())
    (tmp_path/"native").mkdir()
    raw=b"fixture bytes"
    digest=hashlib.sha256(raw).hexdigest()
    (tmp_path/"native"/digest).write_bytes(raw)
    job=SimpleNamespace(device="dev",id="order",seq=3)
    part=dict(sha256=digest,size=len(raw))
    chunks=list(fleet.bundle(job,b"req",[part],"test"))
    assert chunks.pop(0)==b"TP47"+struct.pack(">I",3)+b"req"
    data=b""
    for framed in chunks:
        assert struct.unpack(">I",framed[:4])[0]==len(framed)-4
        obj=json.loads(framed[4:])
        assert (obj['device'],obj['seq'],obj['order'],obj['component'],obj['offset'])==('dev',3,'order',digest,len(data))
        segment=base64.b64decode(obj['data'])
        assert hashlib.sha256(segment).hexdigest()==obj['digest']
        data+=segment
    assert raw==data
    for value in (-1,2,16,True):
        with pytest.raises(ValueError):
            fleet.segment(job,part,value,"test")
