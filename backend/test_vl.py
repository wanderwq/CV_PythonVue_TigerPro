"""Offline API tests. All model calls are intercepted."""

import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask, g
from flask_jwt_extended import create_access_token
from PIL import Image
from werkzeug.exceptions import BadGateway, BadRequest

from extensions import db, jwt
from services import vl_analysis as engine
from services.vl_catalog import BUILTINS, SCENES

spec = importlib.util.spec_from_file_location(
    "vl_api", Path(__file__).parent / "routes/vl.py"
)
vl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vl)
URL = "/api/ai/vl"
CODE = SCENES[0]["code"]


@pytest.fixture
def api(monkeypatch):
    app = Flask("vl-tests")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite://",
        JWT_SECRET_KEY="local-test" * 5,
        TESTING=True,
    )
    db.init_app(app)
    jwt.init_app(app)
    app.register_blueprint(vl.vl_bp)
    user = SimpleNamespace(id=1, org=1, is_admin=True)
    monkeypatch.setattr(vl, "current_context", lambda u: u.org)
    monkeypatch.setattr(vl, "has_perm", lambda u, p: u.is_admin)
    monkeypatch.setattr("security.has_perm", lambda u, p: u.id > 0)
    for key in ("VL_APP_BASE_URL", "VL_APP_MODEL", "VL_APP_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        engine.requests, "post", Mock(side_effect=AssertionError("network disabled"))
    )

    @app.before_request
    def actor():
        g.current_user = user

    with app.app_context():
        db.create_all()
        client = app.test_client()
        client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + create_access_token(
            identity="1"
        )
    yield client, user


def task(*codes):
    return {
        "scenes": [{"code": c} for c in codes],
        "source": "image",
        "name": "example",
        "extra": "检查目标",
        "roi": [100, 100, 900, 900],
    }


@pytest.mark.parametrize("scene", SCENES, ids=lambda s: s["code"])
def test_each_template(api, scene):
    c, _ = api
    data = task(scene["code"])
    assert len(scene["fields"]) >= 3
    for index in (0, -1):
        values = {k: choices[index] for k, choices in scene["fields"].items()}
        data["scenes"][0]["params"] = values
        preview = c.post(URL + "/preview", json=data).json["data"]
        assert scene["prompt"] in preview["prompt"]
        assert all(f"{k}={v}" in preview["prompt"] for k, v in values.items())
    data["scenes"][0]["params"] = {"extra": "unexpected"}
    assert c.post(URL + "/preview", json=data).status_code == 400


def test_no_provider_and_permissions(api):
    c, user = api
    catalog = c.get(URL + "/catalog").json["data"]
    assert (
        len(catalog["items"])
        == len(BUILTINS)
        == len({s["prompt"] for s in SCENES})
        == 30
    )
    assert not catalog["ready"]
    assert submit(c, task(CODE)).status_code == 503
    assert c.post(URL + "/analyze").status_code == 400
    assert c.get(URL + "/records").json["data"]["total"] == 0
    assert c.post(URL + "/preview", json=task(*list(BUILTINS)[:5])).status_code == 400
    assert c.post(URL + "/preview", json=task(CODE, CODE)).status_code == 400
    assert (
        c.post(URL + "/preview", json={"scenes": [], "extra": "有船吗"}).status_code
        == 200
    )
    user.is_admin = False
    assert c.put(URL + "/settings", json={}).status_code == 403
    assert c.put(URL + "/algorithms/" + CODE, json={}).status_code == 403
    user.id = 0
    assert c.get(URL + "/catalog").status_code == 403
    assert c.get(URL + "/catalog", headers={"Authorization": ""}).status_code == 401


def test_reserved_key_and_invalid_provider(api, monkeypatch):
    c, _ = api
    monkeypatch.setenv("VL_APP_BASE_URL", "https://[invalid/v1")
    assert (
        c.put(URL + "/settings", json={"revision": 0, "options": {}}).status_code == 200
    )
    assert c.get(URL + "/algorithms/_defaults").status_code == 400
    assert c.post(URL + "/preview", json=task("_defaults")).status_code == 400
    assert not c.get(URL + "/catalog").json["data"]["ready"]


def test_versions(api):
    c, user = api
    url = URL + "/algorithms/" + CODE
    patch = dict(SCENES[0], action="draft", revision=0, prompt="新规则")
    saved = c.put(url, json=patch).json["data"]
    assert saved["draft"]["prompt"] == "新规则" and saved["active"] == SCENES[0] | {
        "version": "V1.0",
        "change": "内置版本",
    }
    assert c.put(url, json=patch).status_code == 409
    preview = task(CODE)
    preview["scenes"][0]["version"] = "draft"
    assert "新规则" in c.post(URL + "/preview", json=preview).json["data"]["prompt"]
    user.is_admin = False
    assert c.get(url).json["data"]["draft"] is None
    assert c.post(URL + "/preview", json=preview).status_code == 409
    user.is_admin = True
    assert (
        c.put(
            url, json={"action": "publish", "revision": saved["revision"]}
        ).status_code
        == 200
    )
    assert len(c.get(url).json["data"]["versions"]) == 2
    user.org = 2
    assert len(c.get(url).json["data"]["versions"]) == 1


def submit(c, data):
    f = io.BytesIO()
    Image.new("RGB", (100, 100)).save(f, "PNG")
    f.seek(0)
    return c.post(
        URL + "/analyze",
        data={"confirm": "yes", "task": json.dumps(data), "file": (f, "test.png")},
    )


def test_cloud_request_and_private_history(api, monkeypatch):
    c, user = api
    monkeypatch.setenv("VL_APP_API_KEY", "fixture-only")
    monkeypatch.setenv("VL_APP_MODEL", "test-model")
    monkeypatch.setenv(
        "VL_APP_BASE_URL", "https://token-plan.cn-beijing.maas.aliyuncs.com/v1"
    )
    assert engine.provider() is None
    monkeypatch.setenv("VL_APP_BASE_URL", "https://example.invalid/v1")
    data = task(CODE, SCENES[1]["code"])
    result = {
        "checks": [
            {"code": s["code"], "status": status, "evidence": "示例"}
            for s, status in zip(data["scenes"], ["命中", "无法判断"])
        ],
        "targets": [{"label": "目标", "evidence": "示例", "bbox": [0, 0, 1001, 100]}],
    }
    post = Mock(
        return_value=Mock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": json.dumps(result)}}],
                "usage": {"total_tokens": 42},
            },
        )
    )
    monkeypatch.setattr(engine.requests, "post", post)
    preview = c.post(URL + "/preview", json=data).json["data"]
    response = submit(c, data)
    assert response.status_code == 200 and b"fixture-only" not in response.data
    row = response.json["data"]
    assert row["status"] == "命中" and row["result"]["targets"][0]["bbox"] is None
    assert (
        post.call_args.kwargs["json"]["messages"][1]["content"][1]["text"]
        == preview["prompt"]
    )
    assert post.call_count == 1
    data["logic"] = "AND"
    assert submit(c, data).json["data"]["status"] == "无法判断"
    result["checks"].pop()
    assert submit(c, data).status_code == 502
    url = URL + "/records/" + str(row["id"])
    change = {"index": 0, "decision": "判断有误", "revision": row["revision"]}
    reviewed = c.put(url, json=change).json["data"]
    assert (
        reviewed["reviews"]["0"]["decision"] == "判断有误"
        and reviewed["result"] == row["result"]
    )
    assert c.put(url, json=change).status_code == 409
    user.org = 2
    assert c.get(url).status_code == 404
    user.org, user.id = 1, 2
    assert c.get(url).status_code == 404 and c.put(url, json=change).status_code == 404


def test_invalid_inputs():
    with pytest.raises(BadRequest):
        engine.prepare_image(io.BytesIO(b"not-an-image"), None)
    with pytest.raises(BadRequest):
        engine.options({"frames": 0})
    with pytest.raises(BadGateway):
        engine.normalize({}, {})
    assert not engine.valid_box([1, 2, 1, 3])
    assert not engine.valid_box([0, 0, float("nan"), 2])


def test_siliconflow_opt_in_dns(monkeypatch):
    monkeypatch.setenv("VL_SILICONFLOW_HTTPS_DNS", "1")
    direct = Mock()
    monkeypatch.setattr(engine.requests, "post", direct)
    dns = Mock(status_code=200)
    dns.json.return_value = {"Answer": [{"type": 5}, {"type": 1, "data": "1.2.3.4"}]}
    lookup = Mock(return_value=dns)
    monkeypatch.setattr(engine.requests, "get", lookup)
    engine._post("https://other.example/v1/chat/completions")
    direct.assert_called_once()
    lookup.assert_not_called()
    prepared = engine.requests.Request("POST", engine._SILICON_API).prepare()
    host, tls = engine._SiliconAdapter().build_connection_pool_key_attributes(
        prepared, True
    )
    assert host["host"] == "1.2.3.4"
    assert tls["server_hostname"] == tls["assert_hostname"] == "api.siliconflow.cn"
    assert tls["cert_reqs"] == "CERT_REQUIRED"
    assert "headers" not in lookup.call_args.kwargs
    monkeypatch.delenv("VL_SILICONFLOW_HTTPS_DNS")
    engine._post(engine._SILICON_API)
    assert direct.call_count == 2


@pytest.mark.parametrize(
    "value", ["127.0.0.1", "169.254.169.254", "224.0.0.1", "invalid"]
)
def test_silicon_dns_rejects_invalid_destinations(monkeypatch, value):
    dns = Mock(status_code=200)
    dns.json.return_value = {"Answer": [{"type": 1, "data": value}]}
    monkeypatch.setattr(engine.requests, "get", Mock(return_value=dns))
    with pytest.raises(BadGateway):
        engine._silicon_ip()


def test_prompt_contains_exact_selected_codes(api):
    c, _ = api
    codes = list(BUILTINS)[:4]
    preview = c.post(URL + "/preview", json=task(*codes)).json["data"]
    example = json.loads(preview["prompt"].splitlines()[-1])
    assert [v["code"] for v in example["checks"]] == codes
    example["checks"][0].update(code="算法001", status="命中")
    with pytest.raises(BadGateway):
        engine.normalize(example, preview)
