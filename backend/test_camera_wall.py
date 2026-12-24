import importlib.util
import time
from pathlib import Path

import pytest

from extensions import db
from models.camera import Camera
from models.project import Project
from services import camera_stream as stream
from services import camera_wall as wall
from test_project_workspace import workspace  # noqa: F401 - pytest fixtures


@pytest.fixture
def api(workspace, monkeypatch):  # noqa: F811
    client, _, user = workspace
    # Register the same child blueprint under a standalone test app.
    from flask import Flask, g

    from extensions import jwt

    app = Flask("wall-tests")
    app.config.update(client.application.config)
    jwt.init_app(app)
    db.init_app(app)
    spec = importlib.util.spec_from_file_location("camera_api", Path(__file__).parent / "routes/camera.py")
    camera = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(camera)
    app.register_blueprint(camera.camera_bp)
    monkeypatch.setattr(wall, "current_context", lambda u: None)
    monkeypatch.setattr(wall, "has_perm", lambda u, perm: perm != "ai:mtmc:list")

    @app.before_request
    def set_user():
        g.current_user = user

    with app.app_context():
        db.create_all()
        db.session.add_all(
            [
                Project(name="同组", owner=1, members=[2]),
                Camera(name="office", source_type="rtsp", source="rtsp://private"),
                Camera(name="停用", status="1"),
            ]
        )
        db.session.commit()
        c = app.test_client()
        c.environ_base.update(client.environ_base)
        yield c, user


URL = "/api/camera/wall"


def plan(project=None):
    return {
        "name": "码头",
        "project": project,
        "config": {"layout": 1, "pages": [[{"id": 1}], [None]], "interval": 30},
    }


def test_access_and_revision(api, monkeypatch):
    c, user = api
    assert c.post(URL + "/plans", json=plan()).status_code == 200
    shared = c.post(URL + "/plans", json=plan(1)).json["data"]
    assert len(c.get(URL).json["data"]["plans"]) == 2
    assert b"rtsp://private" not in c.get(URL).data
    user.is_admin = False
    user.id = 2
    assert len(c.get(URL).json["data"]["plans"]) == 1
    assert c.delete(URL + "/plans/2", json=shared).status_code == 404
    db.session.get(Project, 1).members = []
    db.session.commit()
    assert not c.get(URL).json["data"]["plans"]
    user.id = 1
    change = {**plan(1), **shared, "name": "变更"}
    assert c.post(URL + "/plans", json=change).status_code == 200
    assert c.post(URL + "/plans", json=change).status_code == 409
    monkeypatch.setattr(wall, "projects", dict)
    monkeypatch.setattr(wall, "current_context", lambda u: 42)
    assert not c.get(URL).json["data"]["plans"]


def test_groups_and_invalid_input(api):
    c, _user = api
    assert c.put(URL + "/groups", json={"path": "码头/东", "ids": [1]}).status_code == 200
    assert c.get("/api/camera?group=码头").json["data"]["total"] == 1
    assert c.get("/api/camera?group=/").json["data"]["total"] == 1
    assert c.put(URL + "/groups", json={"path": "a//b", "ids": [1]}).status_code == 400
    assert c.post(URL + "/probe/2").json["data"]["state"] == "停用"
    for cell in ({"id": 3}, {"id": 1, "overlay": "eva:other"}):
        data = plan()
        data["config"]["pages"] = [[cell]]
        assert c.post(URL + "/plans", json=data).status_code == 403
        assert c.post(URL + "/grid", json={"cells": [cell]}).status_code == 403


def test_live_and_release(api, monkeypatch):
    c, _ = api
    monkeypatch.setattr(stream.SharedMjpegHub, "_run", lambda self: None)
    hub = stream.ensure_shared_hub(1, "rtsp", "rtsp://private", 640, 15)
    hub.latest = b"jpeg"
    hub.received.extend([time.time() - 0.1, time.time()])
    with hub.lease():
        status = c.post(URL + "/probe/1").json["data"]
        assert status["clients"] == 1 and status["state"] == "有画面"
        grid = c.post(URL + "/grid", json={"cells": [{"id": 1}] * 6}, buffered=False)
        assert hub.clients == 7 and len(stream._hubs) == 1
        grid.close()
        assert hub.clients == 1
        hub.received[-1] -= 4
        assert wall.snapshot(hub)["state"] == "停滞"
    assert not hub.clients and hub.latest is None
    hub._idle_timer.cancel()
    hub.stop()
    stream._hubs.pop(hub.key)


def test_rtsp_credentials_never_round_trip(api):
    client, _ = api
    url = "/api/camera"
    source = "rtsp://operator:private@office:554/stream?token=temporary"
    data = dict(name="example", sourceType="rtsp", source=source)
    result = client.post(url, json=data)
    assert result.status_code == 200
    row = result.json["data"]
    assert row["source"] == "" and row["sourceConfigured"] and row["sourceReady"]
    endpoint = f"{url}/{row['id']}"
    for response in (result, client.get(url), client.get(endpoint)):
        assert b"private" not in response.data and b"temporary" not in response.data
    row["name"] = "updated"
    assert client.put(endpoint, json=row).status_code == 200
    assert db.session.get(Camera, row["id"]).source == source
    row["source"] = "rtsp://replacement"
    response = client.put(endpoint, json=row)
    assert response.json["data"]["source"] == ""
    assert db.session.get(Camera, row["id"]).source == row["source"]
    row["source"] = ""
    assert client.post(url, json=row).status_code == 400
    assert client.put(url + "/2", json=row).status_code == 400
