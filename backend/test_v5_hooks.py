"""Notification outbox tests. No network or background thread is used."""
import time

import pytest
from flask import Blueprint, Flask

from extensions import db
from models.project import ControlRecord
from services import v5_events as events, v5_hooks as hooks


@pytest.fixture
def app(tmp_path):
    app=Flask(__name__,instance_path=str(tmp_path))
    app.config.update(TESTING=True,SQLALCHEMY_DATABASE_URI="sqlite:///"+str(tmp_path/"hooks.db"),
                      EDGE_V4_PREVIEW=True, EDGE_PREVIEW_WRITES=True)
    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.engine.dispose()


def prepare():
    cfg=ControlRecord(org=3,project=4,kind="v5hook",subject="subscription",actor=1,
                      data=dict(enabled=True,rev="initial",url="https://notify.example",key="k"*32))
    db.session.add(cfg)
    for org,project in [(5,4),(3,9)]:
        db.session.add(ControlRecord(org=org,project=project,kind="v5hook",subject="subscription",actor=1,
                                     data=dict(cfg.data,url="https://unrelated.example")))
    item=hooks.enqueue(dict(org=3,project=4,device="a"*32,binding="b"*32),"evt-1",{"test":True},cfg)
    db.session.commit()
    return cfg,item


@pytest.mark.parametrize("enabled",[False,True])
def test_reconfigure_after_claim_never_uses_cached_subscription(app,monkeypatch,enabled):
    cfg,item=prepare()
    commit=db.session.commit
    calls=[]

    def claim_and_reconfigure():
        commit()
        if not calls:
            calls.append(item.state)
            cfg.data=dict(cfg.data,enabled=enabled,rev="new",url="https://new.example")
            commit()

    monkeypatch.setattr(db.session,"commit",claim_and_reconfigure)
    monkeypatch.setattr(hooks,"send",lambda *args:pytest.fail("sent after reconfiguration"))
    assert hooks.deliver()
    assert calls==["sending"] and item.state=="cancelled"
    assert not hooks.deliver()


def test_lease_fences_late_worker_and_uses_exact_project(app,monkeypatch):
    _,item=prepare()
    calls=[]

    def worker(config,body):
        assert config["url"]=="https://notify.example"
        calls.append(body["delivery"])
        assert not hooks.deliver()
        item.data=dict(item.data,lease="new-worker")
        item.state="done"
        db.session.commit()
        return 503

    monkeypatch.setattr(hooks,"send",worker)
    assert hooks.deliver()
    assert item.state=="done" and item.data["lease"]=="new-worker" and len(calls)==1


def test_maintenance_expires_candidates_without_inbox_activity(app):
    e=events.row(dict(org=3,project=4,device="a"*32,binding="b"*32),
                 "sample","candidate",{},"waiting",b"sample")
    db.session.commit()
    hooks.maintenance(int(time.time())+events.SAMPLE_TTL+30)
    assert e.state=="expired" and e.size==0 and e.content is None


def test_worker_bootstraps_once_on_unrelated_request(app,monkeypatch):
    app.register_blueprint(Blueprint("v5_ops",__name__))
    starts=[]

    class Thread:
        def __init__(self,**kwargs):
            self.kwargs=kwargs

        def start(self):
            starts.append(self)

        def is_alive(self):
            return True

    monkeypatch.setattr(hooks.threading,"Thread",Thread)
    app.test_client().get("/health")
    assert not starts
    app.testing=False
    app.test_client().get("/health")
    app.test_client().get("/health")
    assert len(starts)==1 and starts[0].kwargs["daemon"]
