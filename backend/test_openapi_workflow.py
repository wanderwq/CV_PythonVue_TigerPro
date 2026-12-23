"""Exercise the packaged client against the actual bridge and isolated SQLite routes."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import cv2
from flask import g, request
import numpy as np
import pytest

from extensions import db
from models.training import TrainingDataset, TrainingJob
from services.asset_access import key_owner
from services import openapi_bridge as bridge, training
from test_project_workspace import workspace  # noqa: F401


@pytest.fixture
def transport(workspace, monkeypatch, tmp_path):
    web, folder, _ = workspace
    web.application.config["BASE_DIR"] = str(tmp_path)
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "integrations/ai-platform/scripts"))
    import ai_platform
    import client

    monkeypatch.setattr(client, "profile", lambda: (["https://example.invalid"], "", None))
    monkeypatch.setattr(client, "RESULTS", tmp_path / "results")
    monkeypatch.setenv("AI_PLATFORM_APP_ID", "sample")
    monkeypatch.setenv("AI_PLATFORM_API_KEY", "sample")
    monkeypatch.setattr(bridge, "_service_token", lambda: web.environ_base["HTTP_AUTHORIZATION"].split()[1])
    scopes = ["ai:training:list", "ai:training:query", "ai:training:edit", "ai:training:add",
              "ai:pipeline:edit", "ai:pipeline:query", "ai:pipeline:list"]

    primary = SimpleNamespace(app_pk=2, key_hash="fixture-A")
    db.session.get(TrainingDataset, 1).owner_ref = key_owner(primary)
    db.session.commit()

    def forward(path, method="POST", *, key=primary, **kwargs):
        with web.application.test_request_context("/openapi/v1/x/" + path, method=method, **kwargs):
            g.open_app = SimpleNamespace(id=2, app_id="test", scope_list=lambda: scopes)
            g.open_api_key = key
            return bridge.handle_bridge(request.path.split("/x/")[1])

    def connect(*args):
        conn = Mock()

        def send(method, url, data, headers):
            assert url.startswith("/openapi/v1/x/")
            resp = forward(url.split("/x/")[1], method=method, data=data, headers=headers)
            conn.getresponse.return_value = SimpleNamespace(
                status=resp.status_code, read=lambda size: resp.get_data(), getheader=resp.headers.get)
        conn.request.side_effect = send
        return conn

    monkeypatch.setattr(client, "connect", connect)

    def flow(action, **params):
        result = ai_platform.run("workflow", dict(action=action, params=params, confirm=True))
        return result.get("data", result)

    return forward, flow, folder.parents[2], scopes


def test_multiple_files_and_permissions(transport):
    forward, _, root, scopes = transport
    url = "ai/training/datasets/1/upload"
    resp = forward(url, data={"files": [(BytesIO(b"one"), "one.txt"), (BytesIO(b"two"), "two.txt")]})
    assert resp.get_json()["data"]["saved"] == 2
    for name in ("one", "two"):
        assert (root / "datasets/1/raw" / (name + ".txt")).read_text() == name
    scopes.remove("ai:training:add")
    assert forward(url, data={"file": (BytesIO(b"bad"), "bad.txt")}).status_code == 403
    assert not (root / "datasets/1/raw/bad.txt").exists()


def test_project_to_unpublished_app(transport, tmp_path, monkeypatch):
    _, flow, root, _ = transport
    pid = flow("project_create", name="测试项目")["id"]
    did = flow("dataset_create", projectId=pid, name="船舶样本", format="yolo_flat", classNames=["ship"])["id"]
    assert flow("datasets", projectId=pid, name="船舶")["rows"][0]["id"] == did
    bundle = tmp_path / "训练.zip"
    with ZipFile(bundle, "w") as z:
        for i in range(6):
            raw = cv2.imencode(".jpg", np.full((32, 32, 3), 30*i, dtype=np.uint8))[1].tobytes()
            z.writestr(f"images/ship{i}.jpg", raw)
    assert flow("upload", datasetId=did, file=str(bundle))["zipExtracted"] == 6
    samples = flow("samples", datasetId=did)["samples"]
    assert len(samples) == 6
    assert Path(flow("sample", datasetId=did, stem="ship0")["imagePath"]).read_bytes().startswith(b"\xff\xd8")
    for row in samples:
        flow("labels_save", datasetId=did, stem=row["stem"],
             boxes=[dict(className="ship", cx=.5, cy=.5, w=.25, h=.3)])
    assert flow("quality", datasetId=did)["mode"] == "raw"
    assert flow("build", datasetId=did)["status"] == "ready"
    version = flow("snapshot", projectId=pid, datasetId=did)["id"]
    plan = flow("project_job", projectId=pid, snapshotId=version, device="0", jobName="新任务", workers=8)
    assert plan["status"] == "pending"
    job = db.session.get(TrainingJob, plan["id"])
    assert job.hyperparams_dict()["device"] == "0"
    # Stand in for training and GPU evaluation only.
    job.status = "done"
    job.output_weight_path = "best.pt"
    (root / "best.pt").write_bytes(b"test")
    db.session.commit()
    ids = [flow("project_model", projectId=pid, jobId=job.id, family=f"系列{i}")["id"] for i in range(2)]
    monkeypatch.setattr(training, "validate_model", lambda *a, **kw: {"test": True})
    report = flow("evaluate", projectId=pid, models=ids, dataset=version, split="val", device="cpu")
    assert len(report["results"]) == 2
    draft = flow("app_create", projectId=pid, name="测试应用", chip="NVIDIA GPU", templateId="image-detect")
    assert draft["currentVersion"] == 0
    result = flow("bind", appId=draft["id"], expectedVersion=0, releaseId=ids[0])
    assert result["currentVersion"] == 1
    assert result["dag"]["nodes"][1]["config"]["releaseId"] == ids[0]
    assert len(flow("versions", appId=draft["id"])) == 1


def test_plain_training_and_model_management(transport, monkeypatch, workspace):
    from services import admin_jobs
    web, _, _ = workspace
    _, flow, root, scopes = transport
    web.application.config["MODEL_FOLDER"] = str(root / "models")
    scopes.extend(["ai:model:list", "ai:model:edit", "ai:model:query"])
    queue = Mock(return_value="task-1")
    monkeypatch.setattr(admin_jobs, "enqueue", queue)
    monkeypatch.setattr(admin_jobs, "state", lambda key: dict(status="queued"))
    plan = flow("job_create", datasetId=1, device=0, jobName="测试", workers=8)
    jid = plan["id"]
    queue.assert_not_called()
    flow("start", jobId=jid)
    queue.assert_called_once_with("admin:training-run", args=[jid])
    assert flow("progress", jobId=jid)["queued"]
    assert not flow("logs", jobId=jid, limit=256)["exists"]
    job = db.session.get(TrainingJob, jid)
    job.status = "done"
    job.output_weight_path = "best.pt"
    (root / "best.pt").write_bytes(b"test")
    db.session.commit()
    flow("validate", jobId=jid)
    assert flow("validation", jobId=jid)["status"] == "queued"
    mid = flow("register", jobId=jid, category="测试", version="v1",
               modelName="测试模型", modelKey="test-model")["modelId"]
    flow("family_create", modelId=mid, name="系列")
    assert flow("history", modelId=mid)
    draft = flow("app_create", name="测试应用", chip="NVIDIA GPU", templateId="video-detect")
    result = flow("bind", appId=draft["id"], expectedVersion=0, modelId=mid, cameraId=3)
    assert result["dag"]["nodes"][0]["config"]["cameraId"] == 3
    assert result["dag"]["nodes"][1]["config"]["modelId"] == mid


def test_catalog_mapping(transport, monkeypatch):
    import ai_platform
    import client
    from services.openapi_catalog import build_catalog
    catalog = {"domains": [{"endpoints": [dict(e, granted=True) for e in build_catalog() if e["bridgeable"]]}],
               "scopes": []}
    monkeypatch.setattr(client.Client, "call", lambda self, path: (catalog, None))
    report = ai_platform.run("workflow", {"action": "access"})
    assert report["unavailable"] == []


def test_workbuddy_preset_covers_skill_without_wildcards(transport, monkeypatch):
    import ai_platform
    import client
    import json
    from services.openapi_catalog import all_scopes, app_allows_endpoint, build_catalog

    preset = Path(__file__).parents[1] / "frontend/frontend_admin/src/views/system/openApp/workbuddyScopes.json"
    scopes = [s for group in json.loads(preset.read_text()).values() for s in group]
    assert len(scopes) == len(set(scopes)) == 18
    assert {"vl:read", "vl:analyze", "vl:review"} <= set(scopes)
    assert set(scopes) <= set(all_scopes())
    assert all("*" not in s and not s.startswith("domain:") for s in scopes)
    assert {"vision:detect", "vision:ocr", "jobs:read", "water:read", "ai:model:list"} <= set(scopes)
    endpoints = [dict(e, granted=app_allows_endpoint(scopes, e)) for e in build_catalog() if e["bridgeable"]]
    catalog = {"domains": [{"endpoints": endpoints}], "scopes": scopes}
    monkeypatch.setattr(client.Client, "call", lambda self, path: (catalog, None))
    report = ai_platform.run("workflow", {"action": "access"})
    assert not report["missing"] and not report["unavailable"]


def test_key_bound_dataset_and_job(transport, workspace):
    web, _, _ = workspace
    forward, flow, root, scopes = transport
    scopes.extend(["skill:dataset:delete", "ai:training:remove"])
    other = SimpleNamespace(app_pk=2, key_hash="fixture-B")
    ds = flow("dataset_create", name="本人数据", format="yolo_flat", classNames=["船"])
    did = ds["id"]
    assert ds["ownedByMe"] is True
    url = f"ai/training/datasets/{did}"
    assert forward(url, "GET", key=other).get_json()["data"]["ownedByMe"] is False
    assert forward(url, "PUT", json={"name": "新名称", "owner_ref": key_owner(other)}).status_code == 200
    assert forward(url + "/upload", data={"file": (BytesIO(b"original"), "boat.jpg")}).status_code == 200
    folder = root / "datasets" / str(did) / "raw"
    for suffix, method, body in [
        ("", "PUT", {"name": "不可改"}),
        ("/build", "POST", {}),
        ("/convert", "POST", {}),
        ("/annotate/labels/boat", "PUT", {"boxes": []}),
        ("/annotate/labels/boat", "DELETE", {}),
        ("/extract-frames", "POST", {}),
        ("", "DELETE", {"confirm": True, "confirmId": did, "confirmName": "新名称"}),
    ]:
        assert forward(url + suffix, method, key=other, json=body,
                       headers={"X-Open-App-Id": "test", "X-Owner-Id": "1"}).status_code == 403
    assert forward(url + "/upload", key=other, data={"file": (BytesIO(b"changed"), "boat.jpg")}).status_code == 403
    assert (folder / "images/boat.jpg").read_bytes() == b"original"
    assert forward(url, "DELETE").status_code == 400
    assert forward(url, "DELETE", json={"confirm": True, "confirmId": did, "confirmName": "旧名称"}).status_code == 400
    assert flow("dataset", datasetId=did)["name"] == "新名称"
    flow("dataset_delete", datasetId=did, confirmName="新名称")
    assert not folder.exists() and not db.session.get(TrainingDataset, did)

    job = flow("job_create", datasetId=1, device="0", jobName="待训练")
    base = f'ai/training/jobs/{job["id"]}'
    for suffix in ("start", "resume", "cancel", "deploy", "validate"):
        assert forward(base + "/" + suffix, key=other, json={}).status_code == 403
    assert forward(base, "DELETE", key=other).status_code == 403
    assert forward("ai/training/datasets/1", "DELETE",
                   json={"confirm": True, "confirmId": 1, "confirmName": "ships"}).status_code == 400
    assert web.put("/api/ai/training/datasets/1", json={"name": "管理员修改"}).status_code == 200
    assert forward("ai/training/datasets/1", "PUT", key=other, json={"name": "不可改"}).status_code == 403


def test_model_files_are_isolated_even_with_same_name(transport, workspace):
    web, _, _ = workspace
    forward, flow, root, scopes = transport
    web.application.config.update(MODEL_FOLDER=str(root / "models"), MODEL_ALLOWED_EXT={".pt"})
    scopes.extend(["ai:model:add", "ai:model:query", "skill:model:edit", "skill:model:delete"])
    a = SimpleNamespace(app_pk=2, key_hash="fixture-A")
    b = SimpleNamespace(app_pk=2, key_hash="fixture-B")

    def weight(key, raw):
        resp = forward("ai/model/upload", key=key, data={"modelKey": "same", "file": (BytesIO(raw), "best.pt")})
        assert resp.status_code == 200
        return resp.get_json()["data"]["filePath"]

    first, second = weight(a, b"one"), weight(b, b"two")
    assert first != second and (root / first).read_bytes() == b"one"
    assert forward("ai/model", key=b, json={"modelName": "其他", "filePath": first}).status_code == 403
    row = forward("ai/model", key=a, json={"modelName": "模型 A", "filePath": first,
                                           "ownerRef": key_owner(b)}).get_json()["data"]
    mid = row["id"]
    assert row["ownedByMe"] and "ownerRef" not in row
    url = f"ai/model/{mid}"
    assert forward(url, "PUT", json={"filePath": second}).status_code == 403
    assert forward(url, "PUT", key=b, json={"description": "不可改"}).status_code == 403
    assert forward(url, "DELETE", key=b, json={"confirm": True, "confirmId": mid, "confirmName": "模型 A"}).status_code == 403
    assert forward(url, "DELETE", json={"confirm": False, "confirmId": mid, "confirmName": "模型 A"}).status_code == 400
    assert forward("ai/model/batch-delete", json={"ids": [mid]}).status_code == 403
    scopes.extend(["ai:model:remove", "ai:model:edit"])
    assert forward("ai/model/batch-delete", key=b, json={"ids": [mid]}).status_code == 403
    assert forward("ai/model/batch-delete", json={"ids": [mid]}).status_code == 403
    for suffix in ("versions", "fetch", "convert-weight"):
        assert forward(url + "/" + suffix, key=b, json={"name": "禁止"}).status_code == 403
    assert forward(url + "/image-settings", "PUT", key=b, json={}).status_code == 403
    assert forward("ai/model/convert", key=b, json={"modelId": mid}).status_code == 403
    assert flow("model_edit", modelId=mid, modelName="新模型")["modelName"] == "新模型"
    assert (root / first).read_bytes() == b"one"
    flow("model_delete", modelId=mid, confirmName="新模型")
    assert not (root / first).exists() and (root / second).read_bytes() == b"two"


def test_legacy_resources_and_authentication_boundary(transport, workspace):
    web, _, _ = workspace
    forward, _, _, scopes = transport
    scopes.append("*:*:*")
    ds = db.session.get(TrainingDataset, 1)
    ds.owner_ref = None
    db.session.commit()
    url = "ai/training/datasets/1"
    assert forward(url, "PUT", json={"ownerRef": "claimed"}).status_code == 403
    assert forward(url, "PUT", key=None, json={}).status_code == 403
    assert forward(url, "PUT", key=SimpleNamespace(app_pk=7), json={}).status_code == 403
    assert forward(url, "DELETE", json={"confirmId": 1, "confirmName": "ships", "confirm": True}).status_code == 403
    assert web.delete("/api/" + url).status_code == 200


def test_project_and_published_model_ownership(transport, workspace):
    web, _, _ = workspace
    forward, flow, root, scopes = transport
    web.application.config["MODEL_FOLDER"] = str(root / "models")
    scopes.extend(["ai:model:query", "ai:model:edit"])
    other = SimpleNamespace(app_pk=2, key_hash="fixture-B")
    pid = flow("project_create", name="专属项目")["id"]
    assert forward(f"ai/projects/{pid}/data", key=other, json={"datasetId": 1}).status_code == 403
    assert forward(f"ai/projects/{pid}/jobs", key=other, json={"snapshotId": 1}).status_code == 403
    assert forward("ai/training/datasets", key=other, json={"projectId": pid, "name": "无权限"}).status_code == 403
    plan = flow("job_create", datasetId=1, device="0", jobName="测试")
    job = db.session.get(TrainingJob, plan["id"])
    job.status = "done"
    job.output_weight_path = "best.pt"
    (root / "best.pt").write_bytes(b"test")
    db.session.commit()
    mid = flow("register", jobId=job.id, category="测试", version="v1",
               modelName="训练模型", modelKey="owned")["modelId"]
    assert flow("model", modelId=mid)["ownedByMe"]
    assert forward(f"ai/model/{mid}", "PUT", key=other, json={"modelName": "其他"}).status_code == 403


def test_authenticated_same_app_keys_and_revocation(workspace, transport):
    from models.open_app import OpenApp, OpenApiKey
    from security_open import hash_api_key, require_open_scope

    web, _, _ = workspace
    app = OpenApp(app_id="offline-owner", name="offline", qps_limit=0, daily_limit=0)
    app.set_scopes(["ai:training:add", "ai:training:edit"])
    app.keys = [OpenApiKey(key_prefix="same", key_hash=hash_api_key(k)) for k in ("test-a", "test-b")]
    db.session.add(app)
    db.session.commit()

    def call(key, method, path):
        headers = {"X-App-Id": app.app_id, "X-Api-Key": key}
        with web.application.test_request_context("/openapi/v1/x/" + path, method=method,
                                                   headers=headers, json={"name": "密钥测试"}):
            return require_open_scope("")(bridge.handle_bridge)(path)

    base = "ai/training/datasets"
    did = call("test-a", "POST", base).get_json()["data"]["id"]
    url = f"{base}/{did}"
    assert call("test-b", "PUT", url).status_code == 403
    assert call("test-a", "PUT", url).status_code == 200
    OpenApiKey.query.filter_by(key_hash=hash_api_key("test-a")).one().status = "1"
    db.session.commit()
    assert call("test-a", "PUT", url).status_code == 401
    assert call("test-b", "PUT", url).status_code == 403


def test_migration_preserves_unknown_ownership():
    from sqlalchemy import create_engine, text
    from schema_migrations import migrate_schema

    storage = SimpleNamespace(engine=create_engine("sqlite://"))
    tables = ("ai_model", "training_dataset", "training_job", "ai_project")
    with storage.engine.begin() as conn:
        for table in tables:
            conn.execute(text(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)"))
            conn.execute(text(f"INSERT INTO {table}(id) VALUES (17)"))
    migrate_schema(storage)
    migrate_schema(storage)
    with storage.engine.connect() as conn:
        for table in tables:
            assert conn.execute(text(f"SELECT id,owner_ref FROM {table}")).all() == [(17, None)]
