"""Offline checks only. No server, weights, cameras or real inference required."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from flask import Flask, g
from flask_jwt_extended import create_access_token
from werkzeug.exceptions import Forbidden

from extensions import db, jwt
from models.project import Release
from models.training import TrainingDataset, TrainingJob
from services import pipeline_runtime as rt
from services import releases
from services.pipeline_graph import Graph, Packet, join
from services.pipeline_schema import build_template, list_templates, validate_dag


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite://",
        JWT_SECRET_KEY="test-only" * 5,
        UPLOAD_FOLDER=str(tmp_path / "uploads"),
        TESTING=True,
    )
    jwt.init_app(app)
    db.init_app(app)
    spec = importlib.util.spec_from_file_location("project_api", Path(__file__).parent / "routes/projects.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app.register_blueprint(module.project_bp)
    import sys

    monkeypatch.setitem(sys.modules, "routes.projects", module)
    for name in ("training", "pipeline", "ai_model"):
        route_spec = importlib.util.spec_from_file_location(
            name + "_api", Path(__file__).parent / "routes" / (name + ".py")
        )
        api = importlib.util.module_from_spec(route_spec)
        route_spec.loader.exec_module(api)
        app.register_blueprint(getattr(api, name + "_bp"))
    monkeypatch.setattr("security.has_perm", lambda *a: True)
    monkeypatch.setattr(module, "current_context", lambda u: None)
    # Legacy project ACL tests use a synthetic identity without an organization.
    monkeypatch.setattr("services.tenant_scope.bind", lambda u: None)
    user = SimpleNamespace(id=1, is_admin=True)

    @app.before_request
    def set_user():
        g.current_user = user

    with app.app_context():
        db.create_all()
        client = app.test_client()
        client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + create_access_token(identity="1")
        for name in ("River", "Other", "Third"):
            assert client.post("/api/ai/projects", json=dict(name=name)).status_code == 200
        ds = TrainingDataset(
            name="ships", format="yolo", yaml_path="datasets/1/yolo/data.yaml", status="ready"
        )
        ds.set_class_list(["ship"])
        db.session.add(ds)
        db.session.commit()
        folder = tmp_path / "uploads/datasets/1/yolo"
        for i, split in enumerate(["train", "val", "test"]):
            for tree in ("images", "labels"):
                (folder / tree / split).mkdir(parents=True)
            cv2.imwrite(str(folder / f"images/{split}/{i}.jpg"), np.full((24, 24, 3), i * 50, dtype=np.uint8))
            (folder / f"labels/{split}/{i}.txt").write_text("0 .5 .5 .5 .5")
        yield client, folder, user
        db.session.remove()


def test_monitor_reads_legacy_nonfinite_metrics_and_box_charts(workspace):
    client, folder, _ = workspace
    run = folder.parents[2] / "training/runs/4/train_4"
    run.mkdir(parents=True)
    for name in ("results.png", "BoxPR_curve.png", "BoxF1_curve.png"):
        (run / name).write_bytes(b"chart")
    job = TrainingJob(
        job_name="monitor", dataset_id=1, status="done", progress=99,
        log_dir="training/runs/4", run_name="train_4", current_epoch=35, total_epochs=35,
        metrics='{"latest":{"loss":0.25},"history":[{"epoch":4,"val/loss":NaN},{"epoch":35,"loss":0.25}]}',
    )
    db.session.add(job)
    db.session.commit()
    response = client.get(f"/api/ai/training/jobs/{job.id}/progress")
    assert response.status_code == 200
    data = response.get_json()["data"]
    json.dumps(data, allow_nan=False)
    assert data["progress"] == 100
    assert data["metricsHistory"][0] == {"epoch": 4, "val/loss": None}
    assert data["latestMetrics"]["loss"] == 0.25
    assert set(data["charts"]) == {"results.png", "BoxPR_curve.png", "BoxF1_curve.png"}
    assert client.get(data["charts"]["BoxPR_curve.png"]).data == b"chart"
    assert "NaN" in job.metrics


def test_freeze_fork_train(workspace):
    client, folder, user = workspace

    def call(path, **data):
        res = client.post("/api/ai/projects/1/" + path, json=data)
        assert res.status_code == 200, res.get_json()
        return res.get_json()["data"]

    a = call("data", datasetId=1)
    assert a["info"]["counts"] == dict(train=1, val=1, test=1)
    frozen = db.session.get(Release, a["id"])
    (folder / "labels/train/0.txt").write_text("broken")
    assert releases.verify(frozen).is_file()
    did = call("fork/1")["datasetId"]
    raw = folder.parent.parent / str(did) / "raw"
    (raw / "labels/0.txt").write_text("0 .5 .5 .2 .2")
    b = call("data", datasetId=did, parent=a["id"])
    assert b["version"] == 2 and b["info"]["modified"] == 1
    assert call("data", datasetId=did, parent=a["id"])["id"] == b["id"]
    job = call("jobs", snapshotId=1)
    assert job["status"] == "pending"
    for pid, total in [(1, 1), (2, 0), ("invalid", 0)]:
        assert client.get(f"/api/ai/training/jobs?projectId={pid}").json["data"]["total"] == total
    ds, _ = releases.job_inputs(db.session.get(TrainingJob, job["id"]))
    assert Path(ds.yaml_path) == releases.root(frozen) / "data.yaml"
    (releases.root(frozen) / "labels/train/0.txt").write_text("tamper")
    with pytest.raises(ValueError):
        releases.verify(frozen)


def test_grant_chain(workspace):
    client, folder, user = workspace
    url = "/api/ai/projects/"
    assert client.post(url + "1/data", json=dict(datasetId=1)).status_code == 200
    assert (
        client.post(url + "1/grant", json=dict(asset=1, target=2, rights=["use", "delegate"])).status_code
        == 200
    )
    assert client.post(url + "2/grant", json=dict(asset=1, target=3, rights=["download"])).status_code == 403
    assert client.post(url + "2/grant", json=dict(asset=1, target=3, rights=["use"])).status_code == 200
    assert releases.require(3, 1)
    assert client.get(url + "2/download/1").status_code == 403
    assert client.post(url + "2/fork/1").status_code == 403
    assert client.post(url + "1/revoke/1", json={}).status_code == 200
    with pytest.raises(Forbidden):
        releases.require(3, 1)
    user.is_admin = False
    user.id = 55
    assert client.get(url + "1").status_code == 403


def test_duplicate_across_splits(workspace):
    client, folder, _ = workspace
    (folder / "images/test/2.jpg").write_bytes((folder / "images/train/0.jpg").read_bytes())
    assert client.post("/api/ai/projects/1/data", json=dict(datasetId=1)).status_code == 400
    assert Release.query.count() == 0


def test_connectivity_and_execution():
    for row in list_templates():
        validate_dag(build_template(row["id"]), phase=3)
    dag = build_template("ship_review")
    norm = validate_dag(dag, phase=3)
    graph = Graph(norm, {k: (k, k) for k in norm["detectIds"]})
    image = np.zeros((100, 100, 3), np.uint8)
    jpeg = cv2.imencode(".jpg", image)[1].tobytes()
    calls = []

    def detect(path, data, **kwargs):
        calls.append(path)
        box = dict(ship=[10, 10, 60, 60], detail=[10, 10, 20, 20], full=[15, 15, 25, 25])[path]
        return {"detections": [dict(bbox=box, confidence=0.9, className=path)]}

    try:
        dets = graph.tick(jpeg, image, 1, detect, lambda k, t, p: p)
        assert sorted(calls) == ["detail", "full", "ship"]
        assert dets[0]["bbox"] == [15, 15, 25, 25]
        assert len(dets) == 1
        assert graph.tick(jpeg, image, 1.01, detect, lambda k, t, p: p) == []
        for key in norm["detectIds"]:
            norm["nodes"][key]["config"]["cameraRegion"] = [[0.7, 0.7], [1, 0.7], [1, 1], [0.7, 1]]
        assert not graph.tick(jpeg, image, 2, detect, lambda k, t, p: p)
    finally:
        graph.close()
    dag["edges"].pop(0)
    with pytest.raises(ValueError):
        validate_dag(dag, phase=3)


def test_scope_of_joins():
    a = Packet([dict(bbox=[1, 1, 4, 4])])
    b = Packet([dict(bbox=[6, 6, 8, 8])])
    assert not join([a, b], "and").boxes
    assert len(join([a, b], "and", "frame").boxes) == 2
    assert not join([a, Packet()], "and", "frame").boxes
    assert len(join([a, b], "or").boxes) == 2
    assert not join([a, Packet(ready=False)], "and").ready


def test_independent_camera_sessions(monkeypatch):
    monkeypatch.setattr(rt, "_sessions", {})
    a, b, c = [rt.PipelineSession(str(i), p, 1, 42, {}, "", None) for i, p in enumerate((1, 2, 2))]
    rt._register(a)
    rt._register(b)
    with pytest.raises(ValueError):
        rt._register(c)
    rt.stop_run(a.run_key)
    assert b.running and rt.get_session_for_camera(42) == b
    assert rt.get_session_for_camera(42, a.run_key) is None


def test_trial_video_source_and_optional_roi(workspace, monkeypatch):
    from flask import current_app

    from models.camera import Camera

    _, folder, _ = workspace
    app = current_app._get_current_object()
    video = folder / "sample.mp4"
    video.write_bytes(b"fixture")
    db.session.add(Camera(name="video", source="datasets/1/yolo/sample.mp4"))
    db.session.commit()
    dag = build_template("application")
    dag["nodes"] = dag["nodes"][:-1]
    dag["edges"] = [e for e in dag["edges"] if "report" not in e]
    dag["nodes"][1]["config"]["releaseId"] = 1
    seen = []
    monkeypatch.setattr(rt, "_sessions", {})
    monkeypatch.setattr(rt, "_worker_loop", lambda s, kind, src, w, fps: seen.append((kind, src)))
    args = dict(app=app, pipeline_id=1, version_id=1, dag=dag, trial=True, pinned={"model": ("test", "test")})
    session = rt.start_run(**args)
    try:
        session._thread.join(2)
        assert seen == [("file", str(video))]
        assert session._alert_region is None and not session._draw_region
    finally:
        rt.stop_run(session.run_key)
        session.graph.close()
    video.unlink()
    with pytest.raises(ValueError, match="本地文件不可用"):
        rt.start_run(**args)
    assert len(seen) == 1


def test_trial_rollout_failure_and_revert(workspace, monkeypatch):
    import json

    from models.camera import Camera
    from models.pipeline import AiPipeline, AiPipelineVersion
    from models.project import Activity, Binding
    from services import project_deploy as deployment

    client, folder, _ = workspace
    weight = folder / "base.pt"
    weight.write_bytes(b"mock weights")
    a = releases.publish_weight(1, 1, weight, "model", None, {})
    p = AiPipeline(name="project pipeline", current_version=2)
    video = folder / "clip.mp4"
    db.session.add_all(
        [
            p,
            Camera(name="first", source="datasets/1/yolo/clip.mp4"),
            Camera(name="second", source_type="rtsp", source="rtsp://second.invalid/video"),
        ]
    )
    db.session.flush()
    dag = build_template("basic")
    dag.update(projectId=1)
    dag["nodes"][1]["config"]["releaseId"] = a.id
    for ver in [1, 2]:
        db.session.add(AiPipelineVersion(pipeline_id=p.id, version=ver, dag_json=json.dumps(dag)))
    db.session.commit()
    monkeypatch.setattr(rt, "_sessions", {})
    data = dict(action="check", version=1, cameras=[dict(cameraId=1), dict(cameraId=2, conf=0.5)])
    with pytest.raises(ValueError, match="本地文件不可用"):
        deployment.execute(1, data)
    assert Binding.query.count() == 0
    video.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="尚未通过"):
        deployment.execute(1, data)
    db.session.add(Activity(project=1, author=1, action="允许试运行", asset=a.id))
    db.session.commit()

    def full(plans):
        raise ValueError("算力不足")

    monkeypatch.setattr(deployment, "capacity", full)
    with pytest.raises(ValueError, match="算力不足"):
        deployment.execute(1, data)
    assert not rt.list_sessions()
    monkeypatch.setattr(deployment, "capacity", lambda plans: {})
    fail = set()

    def start(**kwargs):
        cid = kwargs["dag"]["nodes"][0]["config"]["cameraId"]
        s = rt.PipelineSession(
            str(len(rt._sessions) + 1),
            kwargs["pipeline_id"],
            kwargs["version_id"],
            cid,
            {},
            "",
            None,
            binding=kwargs["binding"],
            trial=kwargs["trial"],
        )
        rt._register(s)
        s.frame_seq = 10
        s.stats["frames"] = 10
        if cid in fail:
            s.error = "offline"
        return s

    monkeypatch.setattr(rt, "start_run", start)
    for version in [1, 2]:
        data["version"] = version
        data["digest"] = deployment.execute(1, data)["digest"]
        trial = deployment.execute(1, dict(data, action="trial"))
        key = trial["key"]
        assert rt.get_session(key).trial
        if version == 2:
            assert rt.get_session_for_camera(1).version_id == 1
            fail.add(2)
        with pytest.raises(ValueError, match="重新预检"):
            deployment.execute(
                1, dict(data, action="publish", confirm=True, trialKey=key, cameras=data["cameras"][:1])
            )
        result = deployment.execute(1, dict(data, action="publish", confirm=True, trialKey=key))
        assert rt.get_session_for_camera(1).version_id == version
        assert rt.get_session_for_camera(2).version_id == 1
    assert result["paused"] == 2
    deployment.execute(1, dict(action="rollback", binding=Binding.query.filter_by(camera=1).one().id))
    assert rt.get_session_for_camera(1).version_id == 1
    assert len([s for s in rt.list_sessions() if s["running"]]) == 2


def test_registration_and_held_out_comparison(workspace, monkeypatch):
    import yaml

    from services import training

    client, folder, user = workspace
    prefix = "/api/ai/projects/1/"
    data = client.post(prefix + "data", json=dict(datasetId=1)).get_json()["data"]
    plan = client.post(prefix + "jobs", json=dict(snapshotId=data["id"])).get_json()["data"]
    job = db.session.get(TrainingJob, plan["id"])
    job.status = "done"
    job.output_weight_path = "best.pt"
    (folder.parents[2] / "best.pt").write_bytes(b"test-weight")
    model = releases.register_training_result(job)
    assert model.info["snapshotId"] == data["id"] and model.info["job"] == job.id
    assert releases.register_training_result(job).id == model.id

    def validate(path, spec, device):
        assert yaml.safe_load(spec.read_text())["val"] == "images/test"
        assert path.read_bytes() == b"test-weight"
        return {"metric": 0.93}

    monkeypatch.setattr(training, "validate_model", validate)
    res = client.post(
        prefix + "compare", data=dict(models=str(model.id), dataset=str(data["id"]), split="test")
    )
    assert res.status_code == 200
    report = res.get_json()["data"]["report"]
    assert (
        client.post(
            prefix + "review", json=dict(asset=model.id, report=report, reason="通过", approve=True)
        ).status_code
        == 200
    )


def test_trial_isolation_and_gated_database(monkeypatch):
    dag = build_template("vlm")
    dag["nodes"] = [n for n in dag["nodes"] if n["id"] != "n_trk"]
    dag["edges"] = [["n_det", "n_alert"]] + [e for e in dag["edges"] if "n_trk" not in e]
    norm = validate_dag(dag, phase=3)
    graph = Graph(norm, {"n_det": ("stub", "stub")})
    sess = rt.PipelineSession("test", 1, 1, 42, norm, "", None, graph=graph, trial=True)
    calls = []

    def trigger(*args):
        return [dict(type="alert.fired", eventId="test", payload=dict(title="test", message="", detail={}))]

    def persist(*args):
        calls.append("db")
        return dict(id=1)

    monkeypatch.setattr(rt, "_run_alerts", trigger)
    monkeypatch.setattr(rt, "_persist_alert_event", persist)
    monkeypatch.setattr(rt, "_dispatch_event_sinks", lambda s, e: calls.extend(["notify"] * len(e)))
    monkeypatch.setattr(rt, "_vlm_confirm_event", lambda *args: "reject")

    def tick(t):
        return rt._tick(sess, b"", np.zeros((16, 16, 3), np.uint8), t, lambda *a, **k: dict(detections=[]))

    try:
        assert tick(1)[1] and calls == []
        sess.trial = False
        assert not tick(2)[1] and calls == []
        monkeypatch.setattr(rt, "_vlm_confirm_event", lambda *args: "confirm")
        assert tick(3)[1] and calls == ["db", "notify"]
    finally:
        graph.close()


def test_project_drafts_are_private(workspace):
    client, folder, user = workspace
    url = "/api/ai/training/datasets"
    data = client.post(url, json=dict(name="project-only", projectId=1, format="yolo"))
    assert data.status_code == 200
    did = data.get_json()["data"]["id"]
    assert client.get(url + "?projectId=1").get_json()["data"]["total"] == 1
    assert client.get(url + "?projectId=2").get_json()["data"]["total"] == 0
    assert client.post("/api/ai/projects/2/data", json=dict(datasetId=did)).status_code == 403
    user.id = 2
    user.is_admin = False
    assert client.get(url).get_json()["data"]["total"] == 1
    assert client.get(url + "/" + str(did)).status_code == 403
    assert client.get(url + "/1").status_code == 200
    assert client.options(url + "/" + str(did)).status_code == 200


def test_project_pipeline_versions_and_access(workspace):
    client, folder, user = workspace
    path = folder / "model.pt"
    path.write_bytes(b"test")
    model = releases.publish_weight(1, 1, path, "ship", None, {})
    dag = build_template("basic")
    dag["projectId"] = 1
    url = "/api/ai/pipeline"

    def save():
        return client.post(url, json=dict(name="river", dag=dag))

    assert save().status_code == 400
    for node in dag["nodes"]:
        if node["type"] == "detect.yolo":
            node["config"]["releaseId"] = model.id
    result = save()
    assert result.status_code == 200, result.get_json()
    url += "/" + str(result.get_json()["data"]["id"])
    assert client.post(url + "/start").status_code == 400
    assert client.put(url, json=dict(dag=dag)).status_code == 200
    assert len(client.get(url + "/versions").get_json()["data"]) == 2
    assert len(client.get("/api/ai/projects/1/applications").get_json()["data"]["versions"]) == 2
    assert client.delete(url).status_code == 400
    user.id = 2
    user.is_admin = False
    assert client.get(url).status_code == 403
    assert client.get(url + "/versions").status_code == 403


def test_application_catalog_and_live_guards(workspace, monkeypatch):
    client, _, user = workspace
    monkeypatch.setattr(rt, "_sessions", {})
    url = "/api/ai/pipeline"
    dag = build_template("basic")
    item = client.post(url, json=dict(name="Standalone", dag=dag)).get_json()["data"]
    path = f"{url}/{item['id']}"
    assert client.put(path, json={"name": "  "}).status_code == 400
    assert client.put(path, json={"status": "1"}).status_code == 200
    assert client.post(path + "/start").status_code == 400
    assert client.put(path, json={"status": "0", "name": "Renamed"}).status_code == 200
    assert client.put(path, json={"dag": dag}).status_code == 200
    live = rt.PipelineSession("run", item["id"], item["versionId"], 1, {}, "", None)
    rt._register(live)
    row = client.get(url + "/applications").get_json()["data"]["rows"][0]
    assert row["currentVersion"] == 2 and row["instances"][0]["version"] == 1
    assert row["name"] == "Renamed" and row["nodeCount"] == 3 and "dag" not in row
    assert client.put(path, json={"status": "1"}).status_code == 400
    assert client.delete(path).status_code == 400
    assert live.running
    rt.stop_run(live.run_key)
    assert client.delete(path).status_code == 200
    assert client.get(url + "/applications").get_json()["data"]["rows"] == []


def test_application_catalog_stale_binding_and_project_isolation(workspace):
    from models.project import Binding

    client, folder, user = workspace
    weight = folder / "test.pt"
    weight.write_bytes(b"fixture")
    release = releases.publish_weight(1, 1, weight, "test", None, {})
    url = "/api/ai/pipeline"
    dag = build_template("basic")
    dag["projectId"] = 1
    dag["nodes"][1]["config"]["releaseId"] = release.id
    item = client.post(url, json=dict(name="Private", dag=dag)).get_json()["data"]
    b = Binding(project=1, pipeline=item["id"], camera=1, active=dict(key="latest", version=item["versionId"]))
    db.session.add(b)
    db.session.commit()
    data = client.get(url + "/applications").get_json()["data"]
    assert data["rows"][0]["instances"][0]["running"] is False
    path = "/api/ai/projects/1/deploy"
    assert client.post(path, json=dict(action="stop", binding=b.id, runKey="previous")).status_code == 400
    assert b.active["key"] == "latest"
    assert client.post(path, json=dict(action="stop", binding=b.id, runKey="latest")).status_code == 200
    user.id, user.is_admin = 21, False
    assert client.get(url + "/applications").get_json()["data"] == {"rows": [], "projects": []}
    assert client.put(f"{url}/{item['id']}", json={"status": "1"}).status_code == 403


def test_creation_gallery_and_draft_lifecycle(workspace):
    import base64

    client, _, _ = workspace
    url = "/api/ai/pipeline"
    gallery = client.get(url + "/application-templates").get_json()["data"]
    assert len(gallery["rows"]) == len({row["id"] for row in gallery["rows"]}) == 32
    assert {row["category"] for row in gallery["rows"]} == set(gallery["categories"])
    assert sum(row["service"] == "图片服务" for row in gallery["rows"]) == 11
    for template in gallery["rows"]:
        recipe = dict(name="  示例  ", chip="NVIDIA GPU", templateId=template["id"])
        res = client.post(url + "/applications", json=recipe)
        assert res.status_code == 200, (template["id"], res.get_json())
        draft = res.get_json()["data"]
        assert draft["name"] == "示例" and draft["currentVersion"] == 0
        path = f"{url}/{draft['id']}"
        dag = client.get(path).get_json()["data"]["dag"]
        assert dag["nodes"][0]["type"] == ("source.image" if template["service"] == "图片服务" else "source.rtsp")
        validate_dag(dag, phase=3)
        assert client.get(path + "/versions").get_json()["data"] == []
        assert client.post(path + "/start").status_code == 400
        assert client.delete(path).status_code == 200

    jpg = cv2.imencode(".jpg", np.zeros((90, 160, 3), dtype=np.uint8))[1]
    cover = "data:image/jpeg;base64," + base64.b64encode(jpg).decode()
    recipe = dict(name="位置检测", chip="NVIDIA GPU", templateId="video-detect", cover=cover)
    for invalid in (dict(name=" "), dict(chip="unknown"), dict(projectId=True), dict(templateId="unknown"),
                    dict(cover="data:image/jpeg;base64,QQ=="), dict(cover="data:image/svg+xml,test")):
        assert client.post(url + "/applications", json={**recipe, **invalid}).status_code == 400
    assert not client.get(url + "/applications").get_json()["data"]["rows"]

    draft = client.post(url + "/applications", json=recipe).get_json()["data"]
    path = f"{url}/{draft['id']}"
    assert client.get(path + "/cover").data.startswith(b"\xff\xd8")
    dag = client.get(path).get_json()["data"]["dag"]
    assert client.put(path, json=dict(dag=dag)).status_code == 400
    dag["nodes"][1]["config"]["modelKey"] = "sample"
    for version in [1, 2]:
        result = client.put(path, json=dict(dag=dag)).get_json()["data"]
        assert result["currentVersion"] == version and result["hasCover"]
        assert result["templateId"] == "video-detect"
        assert len(client.get(path + "/versions").get_json()["data"]) == version
    copy = client.post(url, json=dict(name="copy", dag=dag, copyFrom=draft["id"])).get_json()["data"]
    assert copy["hasCover"] and copy["chip"] == "NVIDIA GPU"
    assert client.delete(path).status_code == 200
    assert client.get(path + "/cover").status_code == 404


def test_application_project_drafts_and_edge_target(workspace):
    from services.project_deploy import prepare

    client, _, user = workspace
    url = "/api/ai/pipeline"
    body = dict(name="专用设备", chip="BM1684", templateId="video-ocr")
    app = client.post(url + "/applications", json=body).get_json()["data"]
    path = f"{url}/{app['id']}"
    dag = client.get(path).get_json()["data"]["dag"]
    assert client.put(path, json=dict(dag=dag)).status_code == 200
    assert "尚未接入" in client.post(path + "/start").get_json()["message"]

    body["projectId"] = 1
    app = client.post(url + "/applications", json=body).get_json()["data"]
    path = f"{url}/{app['id']}"
    draft = client.get(path).get_json()["data"]
    assert not client.get("/api/ai/projects/1/applications").get_json()["data"]["versions"]
    with pytest.raises(ValueError, match="待配置"):
        prepare(1, draft["versionId"], {})
    user.id, user.is_admin = 2, False
    assert client.get(path + "/cover").status_code == 403
    assert client.post(url + "/applications", json=body).status_code == 403
    assert client.delete(path).status_code == 403
    user.id, user.is_admin = 1, True
    version = client.put(path, json=dict(dag=draft["dag"])).get_json()["data"]
    saved = client.get("/api/ai/projects/1/applications").get_json()["data"]["versions"]
    assert "尚未接入" in saved[0]["blocked"]
    with pytest.raises(ValueError, match="尚未接入"):
        prepare(1, version["versionId"], {})
    assert client.delete(path).status_code == 400


@pytest.fixture
def template_test(workspace, monkeypatch):
    import sys
    from io import BytesIO
    from services.application_templates import build_draft
    from services import pipeline_preview

    client, _, user = workspace
    monkeypatch.setattr(rt, "_resolve_model_path", lambda *_: ("local", "object"))
    monkeypatch.setitem(sys.modules, "inference", SimpleNamespace(detect_image=lambda *args, **kw: {
        "detections": [{"bbox": [3, 2, 9, 12], "confidence": 0.9, "className": "sample"}]
    }))
    raw = cv2.imencode(".jpg", np.zeros((24, 24, 3), dtype=np.uint8))[1].tobytes()
    dag = build_draft("image-detect", "验证", None)
    dag["nodes"][1]["config"]["modelKey"] = "object"
    url = "/api/ai/pipeline/tests"

    def frame(key, node="n4", position=0):
        data = dict(file=(BytesIO(raw), "test.jpg"), node=node, position=str(position))
        return client.post(f"{url}/{key}/frame", data=data)

    yield client, user, url, dag, raw, frame
    for key, item in list(pipeline_preview._sessions.items()):
        pipeline_preview._sessions.pop(key)
        item.close()


def test_preview_sequence_and_no_external_output(template_test, monkeypatch):
    import json
    from io import BytesIO
    from services import eva_io, pipeline_preview
    from models.pipeline import AiPipelineRun

    client, user, url, dag, raw, frame = template_test
    monkeypatch.setattr(eva_io, "remote", lambda *a: pytest.fail("测试不应调用外部服务"))
    dag["nodes"].append({"id": "report", "type": "sink.http", "config": {}})
    dag["edges"].append(["n4", "report"])
    single = client.post("/api/ai/pipeline/preview", data={
        "dag": json.dumps(dag), "node": "n5", "file": (BytesIO(raw), "sample.jpg")
    })
    assert single.status_code == 200, single.get_json()
    assert single.get_json()["data"]["nodes"]["report"]["skipped"]
    key = client.post(url, json=dict(mode="video", dag=dag)).get_json()["data"]["id"]
    session = pipeline_preview._sessions[key]
    assert frame(key).get_json()["data"]["boxes"][0]["className"] == "sample"
    assert not frame(key, position=0.01).get_json()["data"]["ready"]
    assert frame(key, position=0.5).get_json()["data"]["frame"] == 3
    user.id = 23
    assert frame(key, position=1).status_code == 404
    assert client.delete(f"{url}/{key}").status_code == 200
    user.id = 1
    assert frame(key, position=1).get_json()["data"]["frame"] == 4
    assert frame(key, position=0.3).status_code == 400
    assert session.stopped.is_set()
    assert key not in pipeline_preview._sessions
    assert AiPipelineRun.query.count() == 0
    assert not rt.list_sessions()


def test_preview_managed_camera_and_cleanup(template_test, monkeypatch):
    from models.camera import Camera
    from services import pipeline_preview as preview

    client, _, url, dag, raw, frame = template_test
    camera = Camera(name="demo", source_type="rtsp", source="fake", status="0")
    db.session.add(camera)
    db.session.commit()
    closed = []

    def images(cancelled):
        try:
            while not cancelled():
                yield raw, 1
        finally:
            closed.append(True)

    monkeypatch.setattr(preview, "ensure_shared_hub", lambda *args: SimpleNamespace(subscribe_raw=images))
    body = dict(mode="camera", dag=dag, cameraId=camera.id)
    assert client.post(url, json={**body, "cameraId": "url"}).status_code == 400
    key = client.post(url, json=body).get_json()["data"]["id"]
    assert client.post(f"{url}/{key}/frame", data=dict(node="n4")).status_code == 200
    monkeypatch.setattr(preview, "has_perm", lambda *_: False)
    assert frame(key).status_code == 403
    assert closed and key not in preview._sessions
    assert client.post(url, json=body).status_code == 403
    key = client.post(url, json=dict(mode="webcam", dag=dag)).get_json()["data"]["id"]
    with preview.acquire(key):
        assert frame(key).status_code == 409
    assert frame(key).status_code == 200
    assert client.delete(f"{url}/{key}").status_code == 200
    assert frame(key).status_code == 404
    assert client.delete(f"{url}/{key}").status_code == 200


def test_preview_limits_and_idle_expiry(template_test, monkeypatch):
    from services import pipeline_preview as preview

    client, _, url, dag, _, frame = template_test
    monkeypatch.setattr(preview, "_schedule", lambda: None)
    body = dict(mode="video", dag=dag)
    ids = [client.post(url, json=body).get_json()["data"]["id"] for _ in range(3)]
    assert client.post(url, json=body).status_code == 429
    for key in ids:
        preview._sessions[key].last -= 120
    with preview.acquire(ids[0]):
        preview._expire()
        assert list(preview._sessions) == ids[:1]
    assert frame(ids[1]).status_code == 404
    assert frame(ids[0]).status_code == 200
    assert client.delete(f"{url}/{ids[0]}").status_code == 200


@pytest.mark.parametrize("category,suffix", [
    ("安全帽检测", ".pt"), ("安全帽检测", ".onnx"), ("船舶检测", ".pt"),
    ("烟火检测", ".pt"), ("码头巡检", ".pt"), ("羽毛球检测", ".pt"),
])
def test_training_scene_registration(workspace, category, suffix):
    from flask import current_app
    from models import AiModel

    client, folder, _ = workspace
    root = folder.parents[2]
    current_app.config["MODEL_FOLDER"] = str(root / "models")
    weight = root / ("fixture" + suffix)
    weight.write_bytes(b"fixture weights")
    job = TrainingJob(job_name="训练", dataset_id=1, status="done", output_weight_path=weight.name)
    db.session.add(job)
    db.session.commit()
    url = f"/api/ai/training/jobs/{job.id}/deploy"
    payload = dict(category=category, modelName="现场检测", modelKey="field-4")
    assert client.post(url, json={**payload, "modelKey": "../invalid"}).get_json()["code"] == 400
    result = client.post(url, json=payload).get_json()
    assert result["code"] == 0, result
    model = db.session.get(AiModel, result["data"]["modelId"])
    assert model.category == category and model.task == "object-detection"
    assert model.id == job.output_model_id
    assert model.file_path == "models/field-4/best" + suffix
    assert (root / model.file_path).read_bytes() == weight.read_bytes()
    assert client.post(url, json=payload).get_json()["code"] == 400


def test_revision_lineage_and_weight_guards(workspace, monkeypatch):
    from flask import current_app
    from models import AiModel
    from models.training import ModelRevision

    client, folder, _ = workspace
    root = folder.parents[2]
    current_app.config["MODEL_FOLDER"] = str(root / "models")
    current_app.config["MODEL_ALLOWED_EXT"] = {".pt"}
    path = root / "models/test/best.pt"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"initial")
    model = AiModel(model_name="test", model_key="test", file_path="models/test/best.pt", version="v11")
    db.session.add(model)
    db.session.commit()
    url = f"/api/ai/model/{model.id}"
    jobs = "/api/ai/training/jobs"
    assert not client.get(url + "/versions").json["data"]["versions"]
    assert client.post(url + "/versions", json={"name": "series"}).status_code == 200
    assert client.post(url + "/versions", json={"name": "series"}).status_code == 400
    data = dict(jobName="experiment", datasetId=1, revisionFamily=model.id, nextNumber=2,
                parentNumber=1, baseModel="ignored", revisionNote="night")
    assert client.post(jobs, json={**data, "parentNumber": 2}).status_code == 400
    assert client.post(jobs, json=data).status_code == 200
    assert client.post(jobs, json=data).status_code == 400
    assert TrainingJob.query.count() == 1
    job = TrainingJob.query.one()
    assert job.base_model == model.file_path and job.status == "pending"
    assert client.get(jobs).json["data"]["rows"][0]["revision"]["number"] == 2
    assert client.get("/api/ai/model").json["data"]["rows"][0]["revision"]["count"] == 2
    assert client.post(url + "/versions/2/recommend", json={"reason": "test"}).status_code == 400
    assert client.delete(jobs + f"/{job.id}").status_code == 409
    assert client.delete(url).status_code == 409
    assert client.post("/api/ai/model/batch-delete", json={"ids": [model.id]}).status_code == 409
    assert client.put(url, json={"filePath": "models/test/new.pt"}).status_code == 409
    from io import BytesIO
    assert client.post("/api/ai/model/upload", data={"file": (BytesIO(b"bad"), "best.pt"),
                                                     "modelKey": "test"}).status_code == 409
    assert path.read_bytes() == b"initial"
    path.write_bytes(b"changed")
    assert client.post(jobs + f"/{job.id}/start").status_code == 400
    assert client.post(url + "/versions/1/recommend", json={"reason": "test"}).status_code == 409
    path.write_bytes(b"initial")
    output = root / "training/weights/test.pt"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"best")
    job.output_weight_path = str(output.relative_to(root))
    job.status = "done"
    db.session.commit()
    deploy = jobs + f"/{job.id}/deploy"
    assert client.post(deploy, json={"modelKey": "test2"}).status_code == 200
    assert client.post(deploy, json={"modelKey": "duplicate"}).status_code == 400
    url2 = f"/api/ai/model/{job.output_model_id}/versions"
    for n in (2, 1):
        assert client.post(url2 + f"/{n}/recommend", json={"reason": "test"}).status_code == 200
    assert client.post(jobs, json={**data, "parentNumber": None, "nextNumber": 3, "baseModel": "yolo11s.pt"}).status_code == 200
    history = client.get(url2).json["data"]
    assert [v["parent"] for v in history["versions"]] == [None, 1, None]
    assert history["versions"][1]["dataset"]["classes"] == ["ship"]
    assert [x["number"] for x in history["decisions"]] == [1, 2]
    assert ModelRevision.query.count() == 3
    options = client.get("/api/ai/model/version-options").json["data"]
    assert options[0]["nextNumber"] == 4 and [v["number"] for v in options[0]["bases"]] == [2, 1]
    monkeypatch.setattr("security.has_perm", lambda user, perm: perm != "ai:training:query")
    assert client.get(url2).status_code == 403
    assert client.post(jobs, json={**data, "nextNumber": 4}).status_code == 403


def test_project_preview_only_verified_local_validation_images(workspace, monkeypatch):
    client, folder, user = workspace
    asset = client.post("/api/ai/projects/1/data", json=dict(datasetId=1)).json["data"]
    aid = asset["id"]
    url = f"/api/ai/projects/1/data/{aid}/validation/"
    response = client.get(url + "1?split=test")
    assert response.data == (folder / "images/val/1.jpg").read_bytes()
    assert response.cache_control.no_store and response.mimetype == "image/jpeg"
    assert client.get(url + "0").status_code == client.get(url + "2").status_code == 400
    assert client.get(url.replace("projects/1", "projects/2") + "1").status_code == 403
    user.is_admin = False
    user.id = 9
    assert client.get(url + "1").status_code == 403
    user.id = 1
    user.is_admin = True
    with monkeypatch.context() as patch:
        import sys
        patch.setattr(sys.modules["routes.projects"], "has_perm", lambda _user, _perm: False)
        assert client.get(url + "1").status_code == 403
    stored = releases.root(db.session.get(Release, aid))
    image = stored / "images/val/1.jpg"
    image.write_bytes(b"changed")
    assert client.get(url + "1").status_code == 400
    image.unlink()
    image.symlink_to(folder / "images/val/1.jpg")
    assert client.get(url + "1").status_code == 400
    (stored / "manifest.json").write_text("{}")
    assert client.get(url + "1").status_code == 400


def test_batch_matching_counts_and_undefined_rates():
    from services.batch_detection import score, summary

    target = dict(classId=0, bbox=[0, 0, 10, 10])
    classes = ["ship", "other"]
    prediction = dict(target, confidence=.6)
    row = score([target], [prediction, dict(prediction, classId=1, confidence=.9),
                           dict(prediction, bbox=[0, 0, 5, 10], confidence=.8)], classes)
    assert row["tp"] == 1 and row["fp"] == 2 and row["fn"] == 0
    assert row["boxes"][1]["iou"] == .5 and "match" not in row["boxes"][2]
    negative = score([], [prediction], classes)
    missed = score([target], [], classes)
    stats = summary([row, negative, missed])
    assert stats["precision"] == .25 and stats["recall"] == .5
    assert stats["falseImages"] == 1 and stats["fpImages"] == 2 and stats["fnImages"] == 1
    assert summary([negative])["recall"] is None and summary([missed])["precision"] is None
    with pytest.raises(ValueError):
        score([], [dict(prediction, confidence=float("nan"))], classes)


def test_batch_version_pair_and_project_isolation(workspace, monkeypatch):
    import sys
    import time
    from models import User
    from models.pipeline import AiPipelineRun
    from services import application_batch as batch
    from services.application_templates import build_draft

    client, folder, user = workspace
    db.session.add(User(id=1, username="admin", password_hash="dummy"))
    db.session.commit()
    aid = client.post("/api/ai/projects/1/data", json=dict(datasetId=1)).json["data"]["id"]
    path = folder / "model.pt"
    path.write_bytes(b"mock")
    model = releases.publish_weight(1, 1, path, "ship", None, dict(classes=["ship"], snapshotId=aid))
    dag = build_draft("image-detect", "ship", None)
    dag["projectId"] = 1
    dag["nodes"][1]["config"] = dict(releaseId=model.id, conf=.25)
    app = client.post("/api/ai/pipeline", json=dict(name="ship", dag=dag)).json["data"]["id"]
    dag["nodes"][1]["config"]["conf"] = .55
    assert client.put(f"/api/ai/pipeline/{app}", json=dict(dag=dag)).status_code == 200
    url = f"/api/ai/projects/1/applications/{app}/batches"
    options = client.get(url).json["data"]
    versions = [dict(id=v["id"], output=v["outputs"][0]) for v in options["versions"]]
    assert len(versions) == 2 and options["datasets"][0]["count"] == 1
    body = dict(dataId=aid, versions=versions)
    assert client.post(url, json=dict(body, versions=versions[:1]*2)).status_code == 400
    assert client.post(url, json=dict(body, versions=[dict(versions[0], output="bad")])).status_code == 400
    assert client.get(url.replace("projects/1", "projects/2")).status_code == 403
    with batch.acquire():
        assert client.post(url, json=body).status_code == 400

    def fake(*args, conf, **kwargs):
        return {"detections": [] if conf > .5 else [
            dict(classId=0, className="ship", confidence=.45, bbox=[6, 6, 18, 18])]}

    monkeypatch.setitem(sys.modules, "inference", SimpleNamespace(detect_image=fake))

    def run():
        response = client.post(url, json=body)
        assert response.status_code == 200, response.json
        link = url + "/" + response.json["data"]["id"]
        for _ in range(100):
            time.sleep(.02)
            job = client.get(link).json["data"]
            if job["state"] != "running":
                return link, job
        pytest.fail("evaluation timeout")

    link, job = run()
    assert job["state"] == "done", job
    assert [r["tp"] for r in job["results"]] == [0, 1]
    assert job["total"] == job["done"] == 2
    pair = client.get(link + "/images/1").json["data"]
    assert pair[0]["name"] == "1.jpg" and pair[0]["missed"] == [0]
    assert pair[1]["boxes"][0]["match"] == 0 and len(job["rows"]) == 1
    assert client.get(link + "/images/2").status_code == 400
    user.id = 2
    assert client.get(link).status_code == 404 and not client.get(url).json["data"]["jobs"]
    user.id = 1
    body["versions"] = versions[1:]
    _, single = run()
    assert len(single["results"]) == 1 and single["rows"][0][str(versions[1]["id"])]["missed"] == []
    with monkeypatch.context() as patch:
        def interrupt(*args):
            raise batch.Cancelled()
        patch.setattr(batch, "evaluate", interrupt)
        _, cancelled = run()
        assert cancelled["state"] == "cancelled" and "results" not in cancelled
    (releases.root(db.session.get(Release, aid)) / "labels/val/1.txt").write_text("")
    _, bad = run()
    assert bad["state"] == "failed" and "results" not in bad
    assert AiPipelineRun.query.count() == TrainingJob.query.count() == 0


def test_single_image_missing_dependencies_have_actionable_error(template_test, monkeypatch):
    from services import pipeline_preview

    def unavailable(*args, **kwargs):
        raise ImportError("internal package path")

    monkeypatch.setattr(pipeline_preview, "Preview", unavailable)
    result = template_test[0].post("/api/ai/pipeline/preview")
    assert result.status_code == 503
    assert "预览" in result.json["message"] and "internal" not in result.json["message"]
