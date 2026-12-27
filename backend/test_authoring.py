"""Offline project fixtures for the training and application wizard."""
from pathlib import Path

import pytest
from werkzeug.exceptions import Forbidden

from extensions import db
from models import Role, Menu
from models.ai_model import AiModel
from models.project import BuildRun
from services import builds, releases, publications, tenant_scope
from services.label_quality import check_labels
from test_tenant_scope import tenants, resource_setup


@pytest.fixture()
def lab(tenants):
    client, a, b, admin = resource_setup(tenants)
    client.application.config.update(EDGE_P5_PREVIEW=True, EDGE_P4_PREVIEW=True)
    with client.application.app_context():
        member = Role.query.filter_by(role_key="member").one()
        member.menus.append(Menu(menu_name="EVA", perms="ai:pipeline:*"))
        db.session.commit()
    return client, a, b, admin


def ready_model(asset):
    run = BuildRun(org=10, project=10, author=10, state="ready", plan=dict(
        data=dict(classes=["人"]), onnx=asset.id))
    db.session.add(run)
    db.session.flush()
    root = builds.folder(run.id)
    root.mkdir(parents=True)
    chip = root / "det.bmodel"
    chip.write_bytes(b"test")
    run.evidence = dict(release=asset.id, version=1, onnx=asset.digest, chip="BM1684X",
                        bmodel=releases.sha(chip), precision="FP16", decoder="yolo11-xywh",
                        input=[1, 3, 640, 640], output=[1, 5, 8400], compiler="fixture")
    db.session.commit()


def test_granted_catalog_to_wizard(lab):
    client, a, b, admin = lab
    with client.application.app_context():
        uploads = Path(client.application.config["UPLOAD_FOLDER"])
        path = uploads / "models" / "detector.onnx"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"fixture")
        db.session.add(AiModel(id=500, model_name="入口人员", model_key="human",
                               public_base=True, file_path="models/detector.onnx"))
        db.session.commit()
    url = "/api/ai/projects/10/builds"
    path = "/api/ai/projects/resources"
    select = url+"/model/500"
    assert client.get(select, headers=b).status_code == 403
    assert client.get(select, headers=a).json["data"] == dict(action="grant")
    assert client.get(url, headers=a).json["data"]["catalog"][0]["id"] == 500
    payload = dict(source="public:500", target=10, customer=10, rights=["use"], days=5)
    offer = client.post(path+"/send", headers=admin, json=payload).json["data"]
    assert client.get(select, headers=a).json["data"] == dict(action="grant")
    assert client.get(url, headers=a).json["data"]["onnx"] == []
    assert client.post(url, headers=a, json=dict(onnx=offer["asset"])).status_code == 403
    assert client.post(path+f"/{offer['id']}/revoke", headers=admin).status_code == 200
    offer = client.post(path+"/send", headers=admin, json=dict(payload, rights=["use", "deploy"])).json["data"]
    aid = offer["asset"]
    assert client.get(select, headers=a).json["data"] == dict(action="build", release=aid)
    assert client.get(url, headers=a).json["data"]["onnx"][0]["publicId"] == 500
    with client.application.app_context(), tenant_scope.worker_scope(10):
        asset = builds.onnx_source(10, aid)
        assert releases.verify(asset).name == "detector.onnx"
        assert AiModel.query.filter_by(id=500).first() is None
        with pytest.raises(Forbidden):
            builds.pt_source(10, aid)
        ready_model(asset)
    assert client.get(select, headers=a).json["data"] == dict(action="wizard", release=aid)
    assert client.post(path+f"/{offer['id']}/revoke", headers=admin).status_code == 200
    assert client.get(select, headers=a).json["data"] == dict(action="grant")
    assert client.get("/api/ai/projects/10/publications", headers=a).json["data"]["models"] == []
    with client.application.app_context(), pytest.raises(Forbidden):
        publications.dependency(10, 10, aid)


def test_saved_rules_scoped_to_exact_revision(lab, monkeypatch, tmp_path):
    client, a, b, admin = lab
    path = tmp_path / "det.onnx"
    path.write_bytes(b"fixture")
    with client.application.app_context():
        asset = releases.publish_weight(10, 10, path, "检测模型", None, {"classes":["人"]})
        rid = asset.id
    monkeypatch.setattr(publications, "dependency", lambda *args: {})
    url = "/api/ai/projects/10/publications"
    create = lambda preset: client.post(url+"/indicator", headers=a,
                                        json=dict(preset=preset, model=rid, name="出入口"))
    assert create("other").status_code == 400
    vid = create("crowd").json["data"]
    row = lambda: client.get(url, headers=a).json["data"]["versions"][0]
    first = row()
    assert first["fields"]["Advanced"]["MinObjects"]["Default"] == 3
    assert first["generation"] == 1
    fields = first["fields"]
    fields["Advanced"]["MinObjects"]["Default"] = 8
    fields["Confidence"]["Editable"] = False
    draft = url+f"/{vid}/draft"
    body = dict(fields=fields, generation=1)
    assert client.put(draft, headers=b, json=body).status_code == 403
    assert client.put(draft, headers=a, json=body).json["data"] == dict(generation=2)
    assert client.put(draft, headers=a, json=body).status_code == 409
    assert row()["fields"] == fields
    original = first["app"]
    api = "/api/ai/pipeline"
    dag = publications.indicator(10, rid)
    dag["nodes"][1]["custom"] = {"keep":True}
    updated = client.put(api+f"/{original}", headers=a, json=dict(sourceVersion=vid, dag=dag))
    assert updated.status_code == 200, updated.data
    assert row()["fields"] == fields
    assert row()["generation"] == 1
    second = row()["id"]
    fields["Interval"]["Default"] = 8
    assert client.put(url+f"/{second}/draft", headers=a, json=body).status_code == 200
    payload = dict(copyFrom=original, sourceVersion=vid, name="入口副本", dag=dag)
    assert client.post(api, headers=a, json=payload).status_code == 200
    copy = row()
    assert copy["fields"]["Interval"]["Default"] == 30
    assert copy["fields"]["Advanced"]["MinObjects"]["Default"] == 8
    assert copy["app"] != original
    assert client.post(api, headers=a, json=dict(payload, sourceVersion=copy["id"])).status_code == 403


def test_quality_before_training(lab, tmp_path):
    client, a, b, admin = lab
    payload = dict(source="data:lamp", target=10, customer=10, rights=["use","train"], days=5)
    asset = client.post("/api/ai/projects/resources/send", headers=admin, json=payload).json["data"]["asset"]
    url = f"/api/ai/projects/10/builds/quality/{asset}"
    assert client.get(url, headers=b).status_code == 403
    assert client.get(url, headers=a).json["data"] == dict(
        images=4, boxes=4, errors=0, files=[], total=0, canCopy=False)
    label = tmp_path / "label.txt"
    assert "缺少" in check_labels(label, ["人"])[1]
    label.write_text("0 .6 .6 .1 .1\n1 1 2 3 4\n0 0 .5 .1 .1\n0 .5 .5 nan 2")
    level, reason, count = check_labels(label, ["人"])
    assert level == "error" and count == 1
    assert "第 2 行" in reason and "类别编号" in reason and "边界" in reason and "有限数值" in reason
    label.write_text("")
    assert check_labels(label, ["人"])[0] == "warning"


def test_raw_label_diagnostics_lead_to_exact_annotator(lab):
    from PIL import Image
    from models.training import TrainingDataset
    client, a, b, admin = lab
    with client.application.app_context():
        dataset = db.session.get(TrainingDataset, 10)
        dataset.set_class_list(["人"])
        dataset.owner_ref = "user:10"
        dataset.format = "yolo"
        db.session.commit()
        root = Path(client.application.config["UPLOAD_FOLDER"])/"datasets/10/raw"
        for split in ("train", "val"):
            (root / "images" / split).mkdir(parents=True)
            (root / "labels" / split).mkdir(parents=True)
            Image.new("RGB", (30, 50)).save(root / "images" / split / "same.jpg")
        (root / "labels/train/same.txt").write_text("0 .4 .4 .1 .1")
        (root / "labels/val/same.txt").write_text("4 .2 .2 .1 .1")
    api = "/api/ai/training/datasets/10"
    quality = api+"/quality/analyze"
    check = lambda: client.post(quality, headers=a, json=dict(mode="raw")).json["data"]["report"]["files"]
    issues = check()
    assert len(issues) == 1 and issues[0]["stem"] == "val:same" and "类别" in issues[0]["reason"]
    editor = api+"/annotate/labels/"+issues[0]["stem"]
    boxes = [dict(classId=0, cx=.4, cy=.4, w=.3, h=.3)]
    assert client.put(editor, headers=b, json=dict(boxes=boxes)).status_code in (403,404)
    assert client.put(editor, headers=a, json=dict(boxes=boxes)).status_code == 200
    assert check() == []
    assert (root / "labels/train/same.txt").read_text() == "0 .4 .4 .1 .1"
