"""Regression tests for independent and versioned detection head jobs."""
import os
import shutil
from io import BytesIO
from pathlib import Path

import pytest

from extensions import db
from models import AiModel
from models.training import TrainingJob
from services import kyeeai_profiles, model_versions, training
from test_project_workspace import workspace  # noqa: F401

JOBS = "/api/ai/training/jobs"


def test_original_graph_profiles():
    keys = set()
    for sha, (key, width, height, count) in kyeeai_profiles.GRAPHS.items():
        assert len(bytes.fromhex(sha)) == 32
        assert key not in keys  # detection_bases indexes originals by model key
        keys.add(key)
        assert width > 0 and height > 0 and width % 32 == height % 32 == 0
        assert count > 0
        scene = kyeeai_profiles.SCENES.get(key)
        names = list(scene.labels) if scene else []
        if scene:
            assert len(names) == len(set(names)) == count
            assert all(name.strip() for name in names)
        assert kyeeai_profiles.profile({"sha256": sha}) == dict(
            key=key, width=width, height=height, count=count, names=names)
    assert set(kyeeai_profiles.SCENES) <= keys
    assert kyeeai_profiles.profile({"sha256": "0" * 64, "source": "kyeeai"}) is None


def original(workspace, path=None):
    client, folder, _ = workspace
    root = folder.parents[2]
    client.application.config["MODEL_FOLDER"] = str(root / "models")
    target = root / "models/bm-fire/bm-fire.onnx"
    target.parent.mkdir(parents=True)
    if path:
        shutil.copyfile(path, target)
    else:
        target.write_bytes(b"fixture")
    model = AiModel(model_name="明烟明火", model_key="bm-fire", source_url="kyeeai",
                    file_path="models/bm-fire/bm-fire.onnx")
    db.session.add(model)
    db.session.commit()
    return model, target


def test_candidate_and_standalone_guards(workspace, monkeypatch):
    client, folder, _ = workspace
    model, path = original(workspace)
    base = f"kyeeai:{model.id}"
    data = dict(jobName="独立训练", datasetId=1, baseModel=base, channelMap=[1])
    assert client.post(JOBS, json=data).status_code == 400
    monkeypatch.setattr(kyeeai_profiles, "GRAPHS", {model_versions.digest(path): ("bm-fire", 768, 448, 2)})
    options = client.get("/api/ai/training/base-models").json["data"]
    assert any(x["value"] == base and x["headProfile"]["count"] == 2 for x in options)
    for wrong in (None, [], [False], [-2], [2], [0, 1]):
        assert client.post(JOBS, json=dict(data, channelMap=wrong)).status_code == 400
    assert not TrainingJob.query.count()
    assert client.post(JOBS, json=data).status_code == 200
    assert not model_versions.tracked([model.id])
    job = TrainingJob.query.one()
    assert model_versions.check_inputs(job) == path
    assert job.framework == "kyeeai-head"
    assert job.hyperparams_dict()["height"] == 448
    url = f"/api/ai/model/{model.id}/versions"
    assert client.post(url, json={"name": "火焰"}).status_code == 200
    assert client.get(url).json["data"]["versions"][0]["trainable"]
    version = dict(data, revisionFamily=model.id, nextNumber=2, parentNumber=1)
    assert client.post(JOBS, json=version).status_code == 400
    version.pop("baseModel")
    assert client.post(JOBS, json=dict(version, channelMap=[-1])).status_code == 200
    other = TrainingJob.query.filter_by(base_model=model.file_path).one()
    assert model_versions.check_inputs(other) == path
    path.write_bytes(b"changed")
    for item in (job, other):
        with pytest.raises(ValueError):
            model_versions.check_inputs(item)


@pytest.mark.skipif(not os.getenv("KYEEAI_FIRE_TEST_ONNX"), reason="optional original model and Torch required")
@pytest.mark.parametrize("standalone", [False, True])
def test_real_head_worker(workspace, monkeypatch, standalone):
    client, data, _ = workspace
    model, path = original(workspace, os.environ["KYEEAI_FIRE_TEST_ONNX"])
    before = model_versions.digest(path)
    training.write_data_yaml(data, ["ship"])
    monkeypatch.setattr("services.admin_jobs.enqueue", lambda *a, **kw: "fixture")
    url = f"/api/ai/model/{model.id}/versions"
    payload = dict(jobName="测试任务", datasetId=1, channelMap=[-1], device="0", epochs=1)
    if standalone:
        payload.update(baseModel=f"kyeeai:{model.id}")
    else:
        assert client.post(url, json={"name": "测试"}).status_code == 200
        payload.update(revisionFamily=model.id, parentNumber=1, nextNumber=2)
    job = client.post(JOBS, json=payload).json["data"]
    jid = job["id"]
    api = JOBS + "/" + str(jid)
    assert client.post(api + "/start").status_code == 200
    training.run_training_worker(client.application, jid)
    db.session.expire_all()
    job = db.session.get(TrainingJob, jid)
    assert job.status == "done", job.error_message
    assert job.current_epoch == 1 and job.output_weight_path.endswith("best.onnx")
    assert training.run_validate_worker(client.application, jid) is not None
    image = (data / "images/val/1.jpg").read_bytes()
    assert client.post(api + "/test", data={"image": (BytesIO(image), "a.jpg")}).status_code == 200
    assert client.post(api + "/export", json={"format": "onnx"}).status_code == 200
    assert client.post(api + "/deploy", json={"modelKey": "fire-next"}).status_code == 200
    if standalone:
        assert not model_versions.tracked([model.id])
        url = f"/api/ai/model/{job.output_model_id}/versions"
        assert client.post(url, json={"name": "独立版本"}).status_code == 200
    version = client.get(url).json["data"]["versions"][0]
    assert version["trainable"] and version["headProfile"]["names"] == ["ship"]
    assert model_versions.digest(path) == before


def test_version_parameters_and_dataset_links(workspace, monkeypatch):
    client, _, _ = workspace
    model, _ = original(workspace)
    url = f"/api/ai/model/{model.id}/versions"
    assert client.post(url, json={"name": "火焰"}).status_code == 200
    assert client.post(JOBS, json=dict(jobName="对照", datasetId=1, baseModel="yolo11s.pt",
                                       revisionFamily=model.id, nextNumber=2)).status_code == 200
    job = TrainingJob.query.one()
    job.set_hyperparams(dict(imgsz=768, optimizer="AdamW", lr0=0.00045, freeze=0, amp=False,
                             seed=428, hsv_v=0.35, private_setting="hidden"))
    db.session.commit()
    v, base = client.get(url).json["data"]["versions"]
    assert v["parameters"] == dict(imgsz=768, optimizer="AdamW", lr0=0.00045, freeze=0,
                                   amp=False, seed=428, hsv_v=0.35)
    assert v["datasetAvailable"] and not v["datasetChanged"]
    assert "parameters" not in base
    job.dataset.name = "修改后的数据"
    db.session.commit()
    changed = client.get(url).json["data"]["versions"][0]
    assert changed["datasetChanged"] and changed["dataset"]["name"] == "ships"

    def linked():
        return client.get("/api/ai/training/datasets").json["data"]["rows"][0]["revisions"]

    assert linked() == [dict(family=model.id, number=2, jobId=job.id, name="对照")]
    monkeypatch.setattr("security.has_perm", lambda user, perm: perm != "ai:model:query")
    assert linked() == []


def test_still_review_opt_in_does_not_affect_camera_or_other_sources(workspace, monkeypatch):
    client, folder, _ = workspace
    model, _ = original(workspace)
    model.task, model.library = "object-detection", "ultralytics"
    db.session.commit()
    url = f"/api/ai/model/{model.id}/detect"
    image = (folder / "images/val/1.jpg").read_bytes()
    calls = []

    def predict(path, raw, *, conf, draw, model_key, industrial_review=False):
        assert not industrial_review
        import cv2
        import numpy as np
        h, w = cv2.imdecode(np.frombuffer(raw, np.uint8), 1).shape[:2]
        calls.append((conf, draw, model_key))
        return dict(count=1, detections=[dict(classId=1, bbox=[0, 0, w, h], confidence=.65)])

    monkeypatch.setattr("inference.detect_image", predict)

    def post(**kwargs):
        calls.clear()
        result = client.post(url, data=dict(file=(BytesIO(image), "x.jpg"), conf=".4", **kwargs))
        assert result.status_code == 200
        return result.json["data"]

    assert "stability" not in post() and len(calls) == 1
    assert "stability" not in post(stability="1", draw="0") and len(calls) == 1
    row = post(stability="1")["detections"][0]
    assert row["reviewMatches"] == 2 and row["confidence"] == .65
    assert calls == [(.4, draw, "bm-fire") for draw in (True, False, False)]
    model.source_url = "other"
    db.session.commit()
    assert "stability" not in post(stability="1") and len(calls) == 1
