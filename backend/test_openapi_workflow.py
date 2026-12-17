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
from models.training import TrainingJob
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

    def forward(path, method="POST", **kwargs):
        with web.application.test_request_context("/openapi/v1/x/" + path, method=method, **kwargs):
            g.open_app = SimpleNamespace(app_id="test", scope_list=lambda: scopes)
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
    assert len(scopes) == len(set(scopes)) == 12
    assert set(scopes) <= set(all_scopes())
    assert all("*" not in s and not s.startswith("domain:") for s in scopes)
    assert {"vision:detect", "vision:ocr", "jobs:read", "water:read", "ai:model:list"} <= set(scopes)
    endpoints = [dict(e, granted=app_allows_endpoint(scopes, e)) for e in build_catalog() if e["bridgeable"]]
    catalog = {"domains": [{"endpoints": endpoints}], "scopes": scopes}
    monkeypatch.setattr(client.Client, "call", lambda self, path: (catalog, None))
    report = ai_platform.run("workflow", {"action": "access"})
    assert not report["missing"] and not report["unavailable"]
