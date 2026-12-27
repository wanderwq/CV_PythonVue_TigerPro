"""Offline integration tests with real tenant membership and disposable SQLite."""
from copy import deepcopy
from pathlib import Path
from PIL import Image
import pytest

from extensions import db
from models.project import FleetJob
from models.training import TrainingDataset
from services import v5_evaluation as evaluation, v5_market as market
from test_authoring import lab
from test_customer_workspace import api_module
from test_tenant_scope import tenants

BASE = "/api/ai/v5/quality/10/"


def sample():
    truth = dict(time=12, area="入口", type="进入")
    clip = dict(camera="east", start=0, duration=4000, offline=[[0, 1]], light="日间", station="入口",
                occlusion="无遮挡", source="a"*64, truth=[truth, dict(truth, time=13)],
                alerts=[dict(truth, stored=14)], count=None)
    return dict(kind="event", origin="field", window=5, trainSources=["b"*64], clips=[clip],
                criteria=dict(cameras=1, hours=1, events=1, recall=.5, falsePerDay=2, p95=2),
                environment=dict(fps=5, concurrency=1, resolution="1080p", dropped=0, load=50,
                                 software="test", hardware="BM1684X"))


def test_reproducible_score():
    data = sample()
    report = evaluation.score(data)
    assert report == evaluation.score(deepcopy(data)) and not report["blocked"]
    m = report["metrics"]
    assert (m["recall"], m["missed"], m["hours"], m["p95"]) == (.5, 1, 3999/3600, 2)
    assert report["errors"][0]["missed"][0]["time"] == 13
    assert evaluation.score(dict(data, origin="synthetic"))["blocked"]
    assert evaluation.score(dict(data, trainSources=[]))["blocked"]
    with pytest.raises(ValueError, match="同源"):
        evaluation.score(dict(data, trainSources=["a"*64]))
    with pytest.raises(ValueError, match="重复"):
        evaluation.score(dict(data, clips=data["clips"]*2))
    clip = data["clips"][0]
    clip["truth"] = []
    r = evaluation.score(data)
    assert r["metrics"]["falsePerDay"] == 24*3600/3999
    assert r["metrics"]["recall"] is None and "p95" in r["blocked"]
    clip["offline"] = [[10, 20]]
    with pytest.raises(ValueError, match="离线"):
        evaluation.score(data)
    with pytest.raises(ValueError):
        evaluation.score(dict(data, window=float("nan")))


def test_count_and_event_separation():
    data = sample()
    data["kind"] = "count"
    data["criteria"].update(mae=.1, segments=1, wrongDirection=0)
    data["clips"][0]["count"] = dict(actual=0, predicted=2, wrongDirection=1)
    r = evaluation.score(data)
    assert r["metrics"]["emptySegments"] == 1
    assert r["metrics"]["mae"] == 2 and set(r["blocked"]) == {"wrongDirection", "mae"}


@pytest.fixture()
def quality(lab):
    client, a, b, admin = lab
    app = client.application
    app.config.update(EDGE_P6_PREVIEW=True)
    app.register_blueprint(api_module("v5_quality").v5_quality_bp)
    return client, a, b, admin


def test_market_review_receipt_and_gating(quality):
    client, a, b, admin = quality
    url = BASE+"market"
    assert client.get(url, headers=b).status_code == 403
    assert client.get(BASE+"reports", headers=b).status_code == 403
    assert client.get(BASE+"assets", headers=b).status_code == 403
    listing = client.get(url, headers=a).json["data"]
    entry = next(x for x in listing if x["app"]["ID"] == "p5-native-yolov5")
    key, app = entry["key"], entry["app"]
    body = dict(key=key, input=sample(), job="1"*32)
    reports = BASE+"reports"
    assert client.post(reports, headers=a, json=body).status_code == 400
    with client.application.app_context():
        db.session.add(FleetJob(id=body["job"], project=10, device="2"*32, author=10, op="deploy",
                                seq=1, created=55, due=0, state="done", detail=dict(order=dict(App=app))))
        db.session.commit()
    report = client.post(reports, headers=a, json=body).json["data"]
    assert client.post(reports, headers=a, json=body).json["data"]["id"] == report["id"]
    replay = reports+"/"+str(report["id"])
    assert client.get(replay, headers=a).json["data"]["reproduced"]
    assert client.get(replay, headers=b).status_code == 403
    offer = dict(key=key, generation=0, report=report["id"], scene="园区与工地", rights="项目",
                 use="固定机位", limits="强光", fallback="恢复前版", success="昼", failure="夜",
                 action="submit", verified=True)
    send = lambda user, **kw: client.post(url, headers=user, json=dict(offer, **kw))
    assert send(admin).status_code == 403
    assert send(a).status_code == 200
    assert send(a, generation=1, action="approve", review="自审").status_code == 403
    assert send(admin, generation=1, action="approve", review="合格").status_code == 200
    with client.application.app_context():
        assert market.authorized(10, 10, [app]) == []
        assert market.authorized(20, 20, [app]) == [app]
    assert send(a, generation=1, action="acquire").status_code == 409
    assert send(a, generation=2, action="acquire").status_code == 200
    with client.application.app_context():
        assert market.authorized(10, 10, [app]) == [app]
    assert send(admin, generation=3, action="retire", notice="停止新装").status_code == 200
    with client.application.app_context():
        assert market.authorized(10, 10, [app]) == []


def test_proposals_conflicts_and_negative(quality):
    client, a, b, admin = quality
    with client.application.app_context():
        ds = db.session.get(TrainingDataset, 10)
        ds.set_class_list(["人"])
        ds.owner_ref = "user:10"
        ds.format = "yolo_flat"
        db.session.commit()
        folder = Path(client.application.config["UPLOAD_FOLDER"])/"datasets/10"
        images = folder/"raw/images"
        images.mkdir(parents=True)
        (folder/".project").write_text("10")
        Image.new("RGB", (24, 48)).save(images/"frame.png")
    url = BASE+"datasets/10"
    label = folder/"raw/labels/frame.txt"
    assert client.get(url, headers=b).status_code == 403
    assert client.get(BASE+"datasets/20", headers=a).status_code == 403
    assert client.get(BASE+"assets", headers=a).json["data"]["datasets"][0]["id"] == 10
    assert client.get(url, headers=a).json["data"]["samples"][0]["risks"]
    view = lambda: client.get(url+"?stem=frame", headers=a).json["data"]
    send = lambda generation, action, stamp, headers=a, **kw: client.post(url, headers=headers, json=dict(
        stem="frame", generation=generation, action=action, revision=stamp, **kw))
    stamp = view()["revision"]
    assert send(0, "claim", stamp).status_code == 200
    assert send(0, "claim", stamp).status_code == 409
    boxes = [dict(classId=0, cx=.5, cy=.5, w=.5, h=.5)]
    assert send(1, "propose", stamp, boxes=boxes).status_code == 200
    assert not label.exists()
    assert send(2, "accept", stamp).status_code == 403
    assert send(2, "accept", stamp, headers=admin).status_code == 200
    assert label.is_file() and "0.500000" in label.read_text()
    assert send(2, "accept", stamp).status_code == 409
    old = "/api/ai/training/datasets/10/annotate/labels/frame"
    assert client.put(old, headers=a, json=dict(boxes=[], revision=stamp)).status_code == 409
    stamp = view()["revision"]
    assert send(3, "claim", stamp).status_code == 200
    assert send(4, "propose", stamp, boxes=[]).status_code == 200
    assert send(5, "negative", stamp, headers=admin).status_code == 400
    assert send(5, "negative", stamp, confirmed=True).status_code == 403
    assert send(5, "negative", stamp, headers=admin, confirmed=True).status_code == 200
    assert label.read_text() == "" and view()["task"]["status"] == "negative"

    assert client.put(old, headers=a, json=dict(boxes=boxes)).status_code == 409
    assert client.delete(old, headers=a).status_code == 409
    from services import v5_labels, releases
    with client.application.app_context():
        ds = db.session.get(TrainingDataset, 10)
        digest = releases.sha(images/"frame.png")
        files = {"labels/val/frame.txt": releases.sha(label)}
        seen = {digest: "images/val/frame.png"}
        proofs = v5_labels.verify_snapshot(ds, ds.class_list(), files, seen)
        assert proofs[0]["negative"] and proofs[0]["reviewer"] == 1
        with pytest.raises(ValueError, match="构建标签"):
            v5_labels.verify_snapshot(ds, ds.class_list(), {}, seen)
    assert send(6, "claim", view()["revision"]).status_code == 200
    with client.application.app_context():
        ds = db.session.get(TrainingDataset, 10)
        with pytest.raises(ValueError, match="尚未通过标注复核"):
            v5_labels.verify_snapshot(ds, ds.class_list(), files, seen)

def test_execution_preflight_shared_with_publication():
    from services.v5_execution import diagnose
    from services.publications import template_fields
    deps = [dict(id=2, labels=["叉车", "人员"])]
    nodes = [dict(id="input", type="source.rtsp", config={}),
             dict(id="a", type="detect.yolo", config={"releaseId": 2}),
             dict(id="b", type="logic.classes", config={"classes": ["人员"]}),
             dict(id="c", type="sink.db", config={})]
    edges = [("input", "a"), ("a", "b"), ("b", "c")]
    fields = template_fields("line")
    assert not diagnose(nodes, edges, deps, fields)
    nodes[2]["config"]["classes"] = ["不存在"]
    assert "b ·" in diagnose(nodes, edges, deps, fields)[0]
    nodes[2]["config"]["classes"] = ["0"]
    fields["Advanced"]["Duration"] = {"Default": 3}
    issues = diagnose(nodes, edges, deps, fields)
    assert "越线" in issues[0] and "告警节点" in issues[1]
    assert "循环" in diagnose(nodes, edges+[("c", "a")], deps, fields)[0]


def test_compat_project_scope_and_build(quality, tmp_path):
    from services import publications
    from models.project import BuildRun
    client, a, b, _ = quality
    with client.application.app_context():
        run = BuildRun(org=10, project=10, author=10, state="ready", plan=dict(data=dict(classes=["人"])))
        db.session.add(run)
        db.session.flush()
        root = publications.builds.folder(run.id)
        root.mkdir(parents=True)
        chip = root/"det.bmodel"
        chip.write_bytes(b"test artifact")
        model = tmp_path/"model.onnx"
        model.write_bytes(b"test")
        asset = publications.rel.publish_weight(10, 10, model, "人", None, dict(classes=["人"], build=run.id))
        rid = asset.id
        run.evidence = dict(release=rid, version=1, onnx=asset.digest, chip="BM1684X",
                            bmodel=publications.rel.sha(chip), precision="FP16", decoder="yolo11-xywh",
                            input=[1,3,640,640], output=[1,5,8400], compiler="fixture")
        db.session.commit()
    url = "/api/ai/projects/10/publications"
    vid = client.post(url+"/indicator", headers=a, json=dict(name="门禁", model=rid)).json["data"]
    check = BASE+f"compat/{vid}"
    assert client.get(check, headers=b).status_code == 403
    outcome = client.get(check, headers=a).json["data"]
    assert outcome["digest"] and outcome["execution"]["models"]
    chip.write_bytes(b"modified")
    outcome = client.get(check, headers=a).json["data"]
    assert outcome["digest"] is None and outcome["problems"] and outcome["execution"] is None

def test_isolated_prediction_claim_and_timeout(quality, tmp_path, monkeypatch):
    import numpy as np
    import subprocess
    import onnx
    from onnx import helper, numpy_helper
    from models.project import BuildRun
    from services import releases, v5_labels as labels
    client, a, b, admin = quality
    with client.application.app_context():
        ds = db.session.get(TrainingDataset, 10)
        ds.set_class_list(["lamp"])
        ds.owner_ref = "user:10"
        ds.format = "yolo"
        root = labels.root(ds)
        for split, number in (("train", 1), ("test", 2)):
            images = root/"raw/images"/split
            images.mkdir(parents=True)
            Image.new("RGB", (64,64), color=(2, number, 10)).save(images/f"camA__{number}.png")
        (root/".project").write_text("10")
        label = root/"raw/labels/train/camA__1.txt"
        label.parent.mkdir(parents=True)
        label.write_text("0 .5 .5 .2 .2\n"*501)
        run = BuildRun(org=10, project=10, author=10, state="ready", plan=dict(data=dict(classes=["lamp"])))
        db.session.add(run)
        db.session.flush()
        model = tmp_path/"proof.onnx"
        values = np.zeros((1,5,8400), dtype=np.float32)
        values[0,:,0] = [320,320,64,64,.9]
        graph = helper.make_graph(
            [helper.make_node("Constant", [], ["detections"], value=numpy_helper.from_array(values))],
            "fixture", [helper.make_tensor_value_info("images", 1, [1,3,640,640])],
            [helper.make_tensor_value_info("detections", 1, [1,5,8400])])
        onnx.save(helper.make_model(graph, ir_version=8, opset_imports=[helper.make_opsetid("",13)]), model)
        asset = releases.publish_weight(10,10,model,"lamp",None,dict(classes=["lamp"],build=run.id))
        run.evidence = dict(release=asset.id, onnx=asset.digest, decoder="yolo11-xywh")
        uid = run.id
        db.session.commit()
    url = BASE+"datasets/10"
    result = client.get(url, headers=a).json["data"]
    assert any(group["basis"] == "来源前缀" and len(group["splits"]) == 2 for group in result["groups"])
    assert any(group["basis"] == "近似画面" for group in result["groups"])
    view = lambda: client.get(url+"?stem=train:camA__1",headers=a).json["data"]
    stamp = view()["revision"]
    def update(action, rev=0, headers=a):
        return client.post(url, headers=headers, json=dict(stem="train:camA__1", action=action,
            generation=rev, revision=stamp, model=uid, threshold=.5))
    assert update("claim").status_code == 400 and not view()["locked"]
    label.unlink()
    stamp = view()["revision"]
    assert update("predict").status_code == 403
    assert update("claim").status_code == 200
    assert update("claim", 1, admin).status_code == 409
    assert update("predict", 1, admin).status_code == 403
    assert update("predict", 0).status_code == 409
    outcome = update("predict", 1)
    assert outcome.status_code == 200, outcome.json
    assert outcome.json["data"]["boxes"][0]["className"] == "lamp" and not label.exists()
    def timeout(*args, **kw):
        raise subprocess.TimeoutExpired("fixture", 20)
    monkeypatch.setattr(labels.subprocess, "run", timeout)
    assert update("predict", 2).status_code == 400
    assert view()["task"]["generation"] == 2 and not label.exists()
    with client.application.app_context():
        run = db.session.get(BuildRun, uid)
        run.plan = dict(run.plan, onnx=run.evidence["release"])
        db.session.commit()
    assert client.get(BASE+"assets", headers=a).json["data"]["models"] == []
    assert update("predict", 2).status_code == 400
