"""Deletion is scoped to the draft lifecycle. Immutable versions and receipts survive."""
from pathlib import Path
from PIL import Image

from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models.project import Activity, ControlRecord
from models.training import TrainingDataset, TrainingJob
from services import v5_events, v5_labels
from test_authoring import lab
from test_tenant_scope import tenants
from test_v5_quality import BASE, quality


def make_draft(quality):
    client, a, b, admin = quality
    app = client.application
    app.instance_path = app.config["UPLOAD_FOLDER"]
    spec = dict(projectId=10, name="仅一次验收", format="yolo_flat", classNames=["lamp"])
    url = "/api/ai/training/datasets"
    did = client.post(url, headers=a, json=spec).json["data"]["id"]
    root = Path(app.config["UPLOAD_FOLDER"])/"datasets"/str(did)
    folder = root/"raw/images"
    folder.mkdir(parents=True)
    Image.new("RGB", (32,32)).save(folder/"temp.jpg")
    return spec, did, root, url, BASE+f"datasets/{did}"


def test_delete_reuse_scope_history_and_rollback(quality, monkeypatch):
    client, a, b, admin = quality
    spec, did, root, base, api = make_draft(quality)
    url = base+f"/{did}"
    preview = client.get(api+"?stem=temp", headers=a).json["data"]
    assert client.post(api, headers=a, json=dict(action="claim", stem="temp",
                       generation=0, revision=preview["revision"])).status_code == 200
    with client.application.app_context():
        task = ControlRecord.query.filter_by(kind="v5-label").one()
        key = task.subject
        for org, pid, subject, kind in ((20,10,key,"v5-label"), (10,20,key,"v5-label"),
                                        (10,10,key,"v5-market"), (10,10,key.replace(f"{did}-",f"{did}0-"),"v5-label")):
            db.session.add(ControlRecord(org=org, project=pid, actor=1, kind=kind, subject=subject, data={}))
        for n, (org,pid,kind,state,target) in enumerate(((10,10,"sample","accepted",did),
                     (10,20,"sample","accepted",did),(20,10,"sample","accepted",did),
                     (10,10,"sample","accepted",did+1),(10,10,"event","accepted",did),
                     (10,10,"sample","rejected",did))):
            v5_events.row(dict(org=org,project=pid,device="1"*32,binding="2"*32), kind, str(n),
                          dict(dataset=target, file="kept.jpg", reviewer=20, cleanup="pending", cleanupRequest=91), state)
        db.session.commit()
    assert client.delete(url, headers=b).status_code in (403,404)
    with monkeypatch.context() as patch:
        def fail():
            raise SQLAlchemyError("transaction fixture")
        patch.setattr(db.session, "commit", fail)
        res = client.delete(url, headers=a)
        assert res.status_code == 409, res.json
    assert (root/"raw/images/temp.jpg").is_file()
    assert client.get(api+"?stem=temp", headers=a).json["data"]["task"]["status"] == "claimed"
    with client.application.app_context():
        assert v5_events.Entry.query.filter_by(uid="0").one().data["dataset"] == did
    res = client.delete(url, headers=a)
    assert res.status_code == 200, res.json
    assert not root.exists()
    for response in (client.get(url, headers=a), client.delete(url, headers=a)):
        assert response.status_code == 404 and response.is_json
        assert response.json["code"] == 404 and response.json["message"]
    with client.application.app_context():
        assert ControlRecord.query.count() == 4
        assert Activity.query.filter_by(project=10, action="标注复核").count() == 1
        assert Activity.query.filter_by(project=10, action="删除数据集草稿").one().info["clearedLabels"] == 1
        sample = v5_events.Entry.query.filter_by(uid="0").one()
        assert sample.state == "accepted" and sample.data["dataset"] is None
        assert sample.data["deletedDatasetId"] == did and sample.data["datasetDeletedBy"] == 10
        assert sample.data["cleanup"] == "pending" and sample.data["reviewer"] == 20
        assert all("datasetDeletedAt" not in row.data for row in v5_events.Entry.query.filter(v5_events.Entry.uid!="0"))
    # Existing SQLite installs can reuse the largest primary key, even with identical file content.
    assert client.post(base, headers=a, json=spec).json["data"]["id"] == did
    (root/"raw/images").mkdir()
    Image.new("RGB", (32,32)).save(root/"raw/images/temp.jpg")
    item = client.get(api+"?stem=temp",headers=a).json["data"]
    assert item["task"] == {"generation":0,"status":"open"} and not item["locked"]
    assert client.get(api, headers=a).json["data"]["samples"][0]["status"] == "open"


def test_active_training_blocks_delete_and_original_label_rollback(quality, monkeypatch):
    client, a, b, _ = quality
    spec, did, root, base, api = make_draft(quality)
    url = base+f"/{did}"
    labels = url+"/annotate/labels/temp"
    target = root/"raw/labels/temp.txt"
    target.parent.mkdir()
    target.write_text("0 .5 .5 .2 .2")
    with client.application.app_context():
        db.session.add(TrainingJob(job_name="references",work_org=10,dataset_id=did))
        db.session.commit()
    assert client.delete(url, headers=a).status_code == 400
    before = target.read_bytes()
    with monkeypatch.context() as patch:
        def fail():
            raise SQLAlchemyError("fixture")
        patch.setattr(db.session, "commit", fail)
        assert client.delete(labels, headers=a).status_code == 409
        assert target.read_bytes() == before
        box = dict(classId=0, cx=.5, cy=.5, w=.1, h=.2)
        assert client.put(labels, headers=a, json=dict(boxes=[box])).status_code == 409
        assert target.read_bytes() == before


def test_stale_inflight_conflict_never_recreates_draft(quality):
    from werkzeug.exceptions import Conflict
    import pytest
    client, a, _, _ = quality
    spec, did, root, base, api = make_draft(quality)
    with client.application.app_context():
        snapshot = v5_labels.identity(db.session.get(TrainingDataset, did))
    assert client.delete(base+f"/{did}", headers=a).status_code == 200
    with client.application.app_context(), pytest.raises(Conflict):
        with v5_labels.lock(root/"raw"):
            raise AssertionError("deleted path must not be opened")
    assert not root.exists()
    assert client.post(base, headers=a, json=spec).json["data"]["id"] == did
    with client.application.app_context(), pytest.raises(Conflict):
        v5_labels.fresh(snapshot)


def test_preupgrade_orphan_not_adopted_by_new_draft(quality):
    client, a, *_ = quality
    spec, did, root, base, api = make_draft(quality)
    assert client.delete(base+f"/{did}", headers=a).status_code == 200
    with client.application.app_context():
        from services.releases import fingerprint
        # Emulate an older deletion that left stale approvals behind.
        old = f"{did}-" + fingerprint("temp")
        db.session.add(ControlRecord(org=10, project=10, kind="v5-label", subject=old, actor=10,
                                     data=dict(status="proposed", generation=7, stem="temp")))
        v5_events.row(dict(org=10,project=10,device="1"*32,binding="2"*32), "sample", "old",
                      dict(dataset=did, file="old.jpg", reviewer=20, cleanupRequest=17), "accepted")
        db.session.commit()
    assert client.post(base, headers=a, json=spec).json["data"]["id"] == did
    with client.application.app_context():
        assert ControlRecord.query.filter_by(kind="v5-label").count() == 0
        sample = v5_events.Entry.query.filter_by(uid="old").one()
        assert sample.data["dataset"] is None and sample.data["deletedDatasetId"] == did
        assert "datasetDeletedBy" not in sample.data and sample.data["datasetDetachedBy"] == 10
        assert sample.data["cleanupRequest"] == 17
