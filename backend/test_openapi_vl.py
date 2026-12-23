"""In-memory app with the actual Open API auth, client transport and fake inference."""

import io
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from extensions import db
from flask import Blueprint, Flask
from models.open_app import OpenApiCallLog, OpenApiKey, OpenApp
from models.vl import OpenVLRecord
from PIL import Image
from security_open import hash_api_key
from services import openapi_vl as vl
from werkzeug.exceptions import BadGateway

TOKEN = "a" * 32
TASK = {"scenes": [{"code": "VL_HELMET_001"}]}
SCOPES = ["vl:read", "vl:analyze", "vl:review"]


def isolated_app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite://")
    db.init_app(app)
    bp = Blueprint("openapi_v1", __name__, url_prefix="/openapi/v1")
    vl.register_vl_routes(bp)
    app.register_blueprint(bp)
    with app.app_context():
        for cls in (OpenApp, OpenApiKey, OpenApiCallLog, OpenVLRecord):
            cls.__table__.create(db.engine)
        demo = OpenApp(app_id="fixture", name="fixture", qps_limit=0, daily_limit=0)
        demo.set_scopes(SCOPES)
        db.session.add(demo)
        db.session.flush()
        for key in ("fixture-a", "fixture-b"):
            db.session.add(
                OpenApiKey(
                    app_pk=demo.id, key_hash=hash_api_key(key), key_prefix="fixture"
                )
            )
        db.session.commit()
    return app


def transport(web):
    def connect(*args):
        conn = Mock()

        def send(method, url, data, headers):
            resp = web.open(url, method=method, data=data, headers=headers)
            conn.getresponse.return_value = Mock(
                status=resp.status_code,
                read=lambda n: resp.data,
                getheader=resp.headers.get,
            )

        conn.request.side_effect = send
        return conn

    return connect


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(
        vl.engine,
        "provider",
        lambda: ("https://example.invalid", "fixture", "private-fixture"),
    )
    monkeypatch.setattr(
        vl.engine,
        "analyze",
        Mock(
            return_value={
                "targets": [{"label": "人", "bbox": [20, 30, 210, 190]}],
                "checks": [],
                "status": "无法判断",
            }
        ),
    )
    return isolated_app().test_client()


def call(web, path, method="GET", key="fixture-a", **kw):
    return web.open(
        "/openapi/v1/vl/" + path,
        method=method,
        headers={"X-App-Id": "fixture", "X-Api-Key": key},
        **kw,
    )


def frame():
    f = io.BytesIO()
    Image.new("RGB", (160, 100)).save(f, "JPEG")
    f.seek(0)
    return f


def submit(web, task=TASK, confirm="yes", key="fixture-a"):
    return call(
        web,
        "analyze",
        "POST",
        key,
        data={
            "task": json.dumps(task),
            "file": (frame(), "a.jpg"),
            "submissionId": TOKEN,
            "confirm": confirm,
        },
    )


def test_catalog_and_task_validation(web):
    assert call(web, "catalog", key="missing").status_code == 401
    response = call(web, "catalog")
    assert b"private-fixture" not in response.data
    assert len(response.json["data"]["scenes"]) == 30
    for scene in response.json["data"]["scenes"]:
        task = {
            "scenes": [{"code": scene["code"]}],
            "extra": "请检查画面",
            "roi": [50, 50, 770, 770],
        }
        assert call(web, "preview", "POST", json=task).status_code == 200
    preview = call(web, "preview", "POST", json=TASK).json["data"]
    assert preview["detailVersion"] and preview["verificationCodes"] == [
        "VL_HELMET_001"
    ]
    multi = dict(TASK, scenes=TASK["scenes"] + [{"code": "VL_VEST_001"}], logic="AND")
    assert "detailVersion" not in call(web, "preview", "POST", json=multi).json["data"]
    assert (
        call(web, "preview", "POST", json={"extra": "画面是什么？"}).status_code == 200
    )
    for task in (
        {"scenes": []},
        dict(TASK, url="file:///tmp"),
        dict(TASK, roi=[0, 0, 0, 0]),
        dict(TASK, options={"secret": "no"}),
        dict(TASK, scenes=TASK["scenes"] * 5),
    ):
        assert call(web, "preview", "POST", json=task).status_code == 400
    assert submit(web, confirm="no").status_code == 400
    with web.application.app_context():
        app = OpenApp.query.one()
        app.set_scopes(["*"])
        db.session.commit()
    assert submit(web).status_code == 403
    vl.engine.analyze.assert_not_called()


def test_private_idempotent_review(web):
    first = submit(web)
    assert first.status_code == 200
    info = first.json["data"]
    assert info["result"]["imageBase64"] and info["state"] == "completed"
    assert submit(web).json["data"] == info
    assert submit(web, dict(TASK, extra="changed")).status_code == 409
    vl.engine.analyze.assert_called_once()
    path = "records/" + TOKEN
    assert len(call(web, "records").json["data"]["records"]) == 1
    assert call(web, "records", key="fixture-b").json["data"]["records"] == []
    assert call(web, path, key="fixture-b").status_code == 404
    review = {
        "confirm": True,
        "decision": "无法判断",
        "revision": info["revision"],
        "index": 0,
    }
    assert (
        call(web, path + "/review", "PUT", "fixture-b", json=review).status_code == 404
    )
    assert (
        call(web, path + "/review", "PUT", json=dict(review, confirm=False)).status_code
        == 400
    )
    assert call(web, path + "/review", "PUT", json=review).status_code == 200
    assert call(web, path + "/review", "PUT", json=review).status_code == 409
    assert call(web, path).json["data"]["reviews"]["0"]["decision"] == "无法判断"
    assert submit(web, key="fixture-b").json["data"]["reviews"] == {}
    with web.application.app_context():
        assert (
            OpenApiCallLog.query.filter_by(
                capability="vl:analyze", status_code=200
            ).count()
            == 3
        )


def test_failure_reserved(web):
    vl.engine.analyze.side_effect = BadGateway("暂不可用")
    assert submit(web).status_code == 502
    assert call(web, "records/" + TOKEN).json["data"]["state"] == "failed"
    assert submit(web).status_code == 409
    vl.engine.analyze.assert_called_once()


def test_skill_end_to_end(web, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(
        str(Path(__file__).parents[1] / "integrations/ai-platform/scripts")
    )
    import ai_platform
    import client

    monkeypatch.setattr(
        client, "profile", lambda: (["https://example.invalid"], "", None)
    )
    monkeypatch.setattr(client, "connect", transport(web))
    monkeypatch.setattr(client, "RESULTS", tmp_path)
    monkeypatch.setenv("AI_PLATFORM_APP_ID", "fixture")
    monkeypatch.setenv("AI_PLATFORM_API_KEY", "fixture-a")
    file = tmp_path / "图片.jpg"
    file.write_bytes(frame().getvalue())
    result = ai_platform.run(
        "vl_analyze", {"task": TASK, "file": str(file), "confirm": True}
    )
    assert Image.open(result["imagePath"]).width > 160
    assert "imageBase64" not in Path(result["jsonPath"]).read_text()
    assert (
        ai_platform.run("vl_records", {})["records"][0]["submissionId"]
        == result["submissionId"]
    )
    assert (
        ai_platform.run("vl_record", {"submission": result["submissionId"]})["status"]
        == "无法判断"
    )
    review = ai_platform.run(
        "vl_review",
        {
            "submission": result["submissionId"],
            "revision": result["revision"],
            "index": 0,
            "decision": "确认判断",
            "confirm": True,
        },
    )
    assert review["reviews"]["0"]["decision"] == "确认判断"
