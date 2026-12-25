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
    monkeypatch.setattr("services.organization_auth.current_context", lambda u: u.org)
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
            {
                "code": CODE,
                "facts": {
                    "已戴安全帽": 0,
                    "未戴安全帽": 1,
                    "颜色不符": 0,
                    "无法判断": 0,
                },
                "evidence": "示例",
            },
            {
                "code": SCENES[1]["code"],
                "facts": {
                    "已穿反光衣": 0,
                    "未穿反光衣": 0,
                    "颜色不符": 0,
                    "无法判断": 1,
                },
                "evidence": "示例",
            },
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


def compiled(code, params=None, fmt="JSON + BBox"):
    return engine.compile_task(
        {
            "scenes": [{"code": code, "params": params or {}}],
            "format": fmt,
            "extra": "检查目标",
        },
        lambda key, version: dict(BUILTINS[key], version="V1.0"),
        engine.DEFAULTS,
    )


@pytest.mark.parametrize(
    "scene,params,facts,expected",
    [
        (
            "HELMET",
            {},
            {"已戴安全帽": 1, "未戴安全帽": 0, "颜色不符": 0, "无法判断": 0},
            "未命中",
        ),
        (
            "HELMET",
            {},
            {"已戴安全帽": 0, "未戴安全帽": 1, "颜色不符": 0, "无法判断": 0},
            "命中",
        ),
        (
            "HELMET",
            {"最少违规人数": "2"},
            {"已戴安全帽": 1, "未戴安全帽": 1, "颜色不符": 0, "无法判断": 0},
            "未命中",
        ),
        (
            "HELMET",
            {"最少违规人数": "2"},
            {"已戴安全帽": 0, "未戴安全帽": 1, "颜色不符": 0, "无法判断": 1},
            "无法判断",
        ),
        (
            "HELMET",
            {"安全帽颜色": "黄色"},
            {"已戴安全帽": 0, "未戴安全帽": 0, "颜色不符": 1, "无法判断": 0},
            "命中",
        ),
        (
            "VEST",
            {},
            {"已穿反光衣": 2, "未穿反光衣": 0, "颜色不符": 0, "无法判断": 0},
            "未命中",
        ),
        (
            "VEST",
            {},
            {"已穿反光衣": 1, "未穿反光衣": 1, "颜色不符": 0, "无法判断": 1},
            "命中",
        ),
        (
            "VEST",
            {},
            {"已穿反光衣": 0, "未穿反光衣": 0, "颜色不符": 0, "无法判断": 0},
            "未命中",
        ),
        ("VEST", {}, {"已穿反光衣": 1}, "无法判断"),
        (
            "VEST",
            {},
            {"已穿反光衣": 1, "未穿反光衣": -1, "颜色不符": 0, "无法判断": 0},
            "无法判断",
        ),
        (
            "HELMET",
            {},
            {"已戴安全帽": 0, "未戴安全帽": True, "颜色不符": 0, "无法判断": 0},
            "无法判断",
        ),
        ("HELMET", {}, None, "无法判断"),
        (
            "HELMET",
            {},
            {"已戴安全帽": "0", "未戴安全帽": "17", "颜色不符": "0", "无法判断": "0"},
            "命中",
        ),
        (
            "VEST",
            {},
            {"已穿反光衣": "2", "未穿反光衣": "0", "颜色不符": "0", "无法判断": "0"},
            "未命中",
        ),
        (
            "VEST",
            {},
            {"已穿反光衣": "2", "未穿反光衣": "1人", "颜色不符": "0", "无法判断": "0"},
            "无法判断",
        ),
        ("FIRE", {}, {"火焰来源": ["火炬喷口"], "烟雾来源": ["火炬伴生烟"]}, "未命中"),
        ("FIRE", {}, {"火焰来源": ["火炬喷口", "独立明火"], "烟雾来源": []}, "命中"),
        (
            "FIRE",
            {"工业火炬": "一并报告"},
            {"火焰来源": ["火炬喷口"], "烟雾来源": []},
            "命中",
        ),
        (
            "FIRE",
            {"检查类型": "仅烟雾"},
            {"火焰来源": ["独立明火"], "烟雾来源": ["雾或水蒸气"]},
            "未命中",
        ),
        (
            "FIRE",
            {"海雾和水蒸气": "不排除"},
            {"火焰来源": [], "烟雾来源": ["雾或水蒸气"]},
            "命中",
        ),
        ("FIRE", {}, {"火焰来源": ["水面反光"], "烟雾来源": ["无法判断"]}, "无法判断"),
        (
            "FIRE",
            {"水面反光": "一并报告"},
            {"火焰来源": ["水面反光"], "烟雾来源": []},
            "命中",
        ),
        ("FIGHT", {}, {"普通场景动作": [], "体育运动动作": ["击打"]}, "无法判断"),
        (
            "FIGHT",
            {"运动场景": "一并报告"},
            {"普通场景动作": [], "体育运动动作": ["击打"]},
            "命中",
        ),
        ("FIGHT", {}, {"普通场景动作": ["推搡"], "体育运动动作": ["击打"]}, "命中"),
        (
            "FIGHT",
            {"动作": "仅击打"},
            {"普通场景动作": ["推搡"], "体育运动动作": []},
            "未命中",
        ),
    ],
)
def test_rule_decision(scene, params, facts, expected):
    code = f"VL_{scene}_001"
    selected = compiled(code, params)
    item = {
        "code": code,
        "status": "未命中" if expected == "命中" else "命中",
        "facts": facts,
        "evidence": "示例",
    }
    result = engine.normalize({"checks": [item], "targets": []}, selected)
    assert result["status"] == expected
    assert result["checks"][0]["reason"] in result["checks"][0]["evidence"]


def test_duplicate_and_placeholder_boxes():
    code = "VL_CROWD_001"
    box = [10, 20, 410, 320]
    pair = [11, 20, 410, 320]
    response = {
        "checks": [{"code": code, "status": "命中", "evidence": "示例"}],
        "targets": [
            {"label": label, "bbox": coords, "evidence": "示例"}
            for label, coords in [
                ("人群", box),
                ("人群", pair),
                ("其他", box),
                ("人群", [0, 0, 1000, 1000]),
                ("人群", [11, 12, 11, 30]),
                ("人群", [100, 20, 500, 320]),
            ]
        ],
    }
    targets = engine.normalize(response, compiled(code))["targets"]
    assert [t["bbox"] for t in targets] == [
        box,
        None,
        box,
        None,
        None,
        [100, 20, 500, 320],
    ]
    assert targets[1]["originalBox"] == pair
    assert targets[3]["boxIssue"] == "全图占位"
    assert targets[4]["boxIssue"] == "坐标无效"
    plain = engine.normalize(response, compiled(code, fmt="JSON"))
    assert all(t["bbox"] is None and "originalBox" not in t for t in plain["targets"])


def test_custom_prompt_keeps_original_contract():
    selected = engine.compile_task(
        task(CODE),
        lambda key, version: dict(BUILTINS[key], prompt="查验其他情况", version="V2"),
        engine.DEFAULTS,
    )
    assert "facts" not in selected["prompt"]
    obj = {
        "checks": [{"code": CODE, "status": "命中", "evidence": "示例"}],
        "targets": [],
    }
    assert engine.normalize(obj, selected)["status"] == "命中"


@pytest.mark.parametrize("logic,expected", [("OR", "命中"), ("AND", "未命中")])
def test_mixed_scene_rules_and_legacy_status(logic, expected):
    other = "VL_CROWD_001"
    selected = engine.compile_task(
        dict(task(CODE, other), logic=logic),
        lambda key, version: dict(BUILTINS[key], version="V1.0"),
        engine.DEFAULTS,
    )
    schema = json.loads(selected["prompt"].splitlines()[-1])["checks"]
    assert "status" not in schema[0] and "facts" not in schema[1]
    obj = {
        "checks": [
            {"code": other, "status": "命中", "evidence": "三人"},
            {
                "code": CODE,
                "facts": {
                    "已戴安全帽": 1,
                    "未戴安全帽": 0,
                    "颜色不符": 0,
                    "无法判断": 0,
                },
                "evidence": "已戴",
            },
        ],
        "targets": [],
    }
    assert engine.normalize(obj, selected)["status"] == expected


def test_roi_and_plain_json_hints():
    selected = engine.compile_task(
        task("VL_ZONE_001"),
        lambda key, version: dict(BUILTINS[key], version="V1.0"),
        engine.DEFAULTS,
    )
    assert "整张输入即区域" in selected["prompt"]
    plain = compiled("VL_DIGITAL_001", fmt="JSON")
    assert "紧贴数字显示窗" not in plain["prompt"]
    assert json.loads(plain["prompt"].splitlines()[-1])["targets"][0]["bbox"] is None


def _provider_response(obj, tokens=100):
    return Mock(
        status_code=200,
        json=lambda: {
            "choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}}],
            "usage": {"total_tokens": tokens},
        },
    )


def _run_verified(client, monkeypatch, code, facts, targets, second=None, **opts):
    monkeypatch.setattr(
        engine, "provider", lambda: ("https://example.invalid", "vl", "test")
    )
    first = {
        "checks": [{"code": code, "facts": facts, "evidence": "第一轮依据"}],
        "targets": [
            {"label": label, "evidence": "目标证据", "bbox": box}
            for label, box in targets
        ],
    }
    responses = [_provider_response(first)]
    if second is not None:
        responses.append(
            second if isinstance(second, Exception) else _provider_response(second, 23)
        )
    post = Mock(side_effect=responses)
    monkeypatch.setattr(engine, "_post", post)
    data = dict(task(code), verifyBoxes=True)
    data.update(opts)
    row = submit(client, data).json["data"]
    assert client.get(URL + "/records/" + str(row["id"])).json["data"] == row
    return row["result"], post


HELMET_FACTS = {"已戴安全帽": 1, "未戴安全帽": 0, "颜色不符": 0, "无法判断": 0}
BODY = [157, 124, 886, 1000]
HAT = [382, 125, 670, 362]
FLARE = [200, 65, 915, 270]


def test_recheck_helmet_roi_keeps_facts_and_accounts_usage(api, monkeypatch):
    result, post = _run_verified(
        api[0],
        monkeypatch,
        engine.rules.HELMET,
        HELMET_FACTS,
        [("已戴安全帽", BODY)],
        {"boxes": [{"id": 1, "bbox": HAT}], "status": "命中", "checks": []},
    )
    assert post.call_count == 2
    first, second = [call.kwargs["json"] for call in post.call_args_list]
    assert first["model"] == second["model"]
    assert first["messages"][1]["content"][0] == second["messages"][1]["content"][0]
    assert result["status"] == "未命中" and result["checks"][0]["facts"] == HELMET_FACTS
    assert result["targets"][0]["originalBox"] == BODY
    assert result["targets"][0]["bbox"] == HAT
    assert result["tokens"] == 123 and result["boxReview"]["corrected"] == 1


@pytest.mark.parametrize(
    "options,box",
    [
        ({}, HAT),
        ({"format": "JSON"}, BODY),
        ({"verifyBoxes": False}, BODY),
    ],
)
def test_no_second_request(api, monkeypatch, options, box):
    result, post = _run_verified(
        api[0],
        monkeypatch,
        engine.rules.HELMET,
        HELMET_FACTS,
        [("已戴安全帽", box)],
        **options,
    )
    assert post.call_count == 1 and "boxReview" not in result


@pytest.mark.parametrize(
    "answer",
    [
        {"boxes": [{"id": 2, "bbox": FLARE}]},
        {"boxes": [{"id": 2, "bbox": [0, 0, 5000, 100]}]},
        {"boxes": [{"id": 1, "bbox": HAT}]},
        {"boxes": [{"id": 2, "bbox": HAT}, {"id": 2, "bbox": HAT}]},
        engine.requests.Timeout("private-test"),
    ],
)
def test_duplicate_smoke_cannot_change_primary_flame(api, monkeypatch, answer):
    result, post = _run_verified(
        api[0],
        monkeypatch,
        engine.rules.FIRE,
        {"火焰来源": ["火炬喷口"], "烟雾来源": ["火炬伴生烟"]},
        [("火炬喷口火焰", FLARE), ("火炬伴生烟", FLARE)],
        answer,
    )
    assert result["status"] == "未命中" and post.call_count == 2
    assert [t["bbox"] for t in result["targets"]] == [FLARE, None]
    assert "private-test" not in str(result)
    assert result["targets"][1]["originalBox"] == FLARE


def test_missing_fire_targets_get_one_batched_retry(api, monkeypatch):
    flame, smoke = [559, 25, 930, 614], [118, 0, 547, 500]
    result, post = _run_verified(
        api[0],
        monkeypatch,
        engine.rules.FIRE,
        {"火焰来源": ["独立明火"], "烟雾来源": ["独立烟雾"]},
        [("消防员", [24, 762, 89, 972])],
        {"boxes": [{"id": 2, "bbox": smoke}, {"id": 1, "bbox": flame}]},
    )
    assert post.call_count == 2 and result["status"] == "命中"
    assert [t["bbox"] for t in result["targets"]] == [flame, smoke]
    assert result["boxReview"]["corrected"] == 2


def test_mixed_scene_keeps_other_objects_and_repairs_only_missing_fire():
    task_data = {
        "verificationCodes": [engine.rules.FIRE],
        "scenes": [
            {"code": engine.rules.FIRE, "params": {"检查类型": "明火和烟雾"}},
            {"code": "VL_ZONE_001"},
        ],
    }
    person = {"label": "消防员", "bbox": [0, 10, 300, 560]}
    result = {
        "targets": [person.copy()],
        "checks": [
            {
                "code": engine.rules.FIRE,
                "status": "命中",
                "evidence": "火焰",
                "facts": {"火焰来源": ["独立明火"], "烟雾来源": []},
            },
            {"code": "VL_ZONE_001", "status": "命中"},
        ],
    }
    engine.vl_boxes.align(result, task_data)
    pending = engine.vl_boxes.flag(result["targets"], task_data["verificationCodes"])
    assert pending == {1: "火"} and result["targets"][0] == person


def test_large_flame_only_trims_sparse_tail_after_verification():
    image = Image.new("RGB", (256, 256), "black")
    box = [50, 0, 950, 990]
    for color, trimmed in [("grey", False), ("orange", True)]:
        image.paste(color, (64, 20, 191, 151))
        image.paste("orange", (75, 219, 116, 223))
        stream = io.BytesIO()
        image.save(stream, "JPEG")
        targets = [{"label": "火焰", "bbox": box}]
        pending = engine.vl_boxes.flag(targets, [engine.rules.FIRE])
        count = engine.vl_boxes.apply(
            targets, pending, {"boxes": [{"id": 1, "bbox": box}]}, stream.getvalue()
        )
        assert count == int(trimmed)
        if trimmed:
            assert 585 <= targets[0]["bbox"][3] <= 660
            assert targets[0]["bbox"][:3] == box[:3]
            assert targets[0]["originalBox"] == targets[0]["reviewBox"] == box
        else:
            assert targets[0]["bbox"] is None


def detail_task(*codes, **options):
    data = task(*(codes or [engine.rules.HELMET]))
    data.update(verifyBoxes=True, enhance=True)
    data.update(options)
    return engine.compile_task(
        data, lambda k, v: dict(BUILTINS[k], version="V1.0"), engine.DEFAULTS
    )


@pytest.mark.parametrize(
    "opts", [{"verifyBoxes": False}, {"format": "JSON"}, {"enhance": False}]
)
def test_zoom_requires_explicit_single_builtin(opts):
    assert "detailVersion" not in detail_task(**opts)
    assert "detailVersion" not in detail_task(engine.rules.FIRE, engine.rules.HELMET)
    assert "detailVersion" not in detail_task(engine.rules.VEST)
    assert detail_task()["maxRequests"] == 8


def zoom_post(monkeypatch, answers):
    monkeypatch.setattr(
        engine, "provider", lambda: ("https://example.invalid", "vl", "test")
    )
    post = Mock(side_effect=answers)
    monkeypatch.setattr(engine, "_post", post)
    return post


def picture():
    f = io.BytesIO()
    Image.new("RGB", (500, 500)).save(f, "JPEG")
    return f.getvalue()


def person(b, label="未戴安全帽"):
    return {"box_2d": b, "label": label, "note": "头顶可见"}


def test_zoom_full_and_tiles_merge_before_threshold(api, monkeypatch):
    import base64

    client = api[0]
    data = dict(task(engine.rules.HELMET), enhance=True, verifyBoxes=True)
    data["scenes"][0]["params"] = {"最少违规人数": "2"}
    fake = [
        {"people": p}
        for p in [
            [person([450, 120, 510, 180])],
            [person([750, 200, 850, 300])],
            [person([83, 200, 183, 300])],
            [person([200, 400, 300, 500], "已戴安全帽")],
            [person([0, 400, 40, 500])],
        ]
    ]
    post = zoom_post(monkeypatch, [_provider_response(x) for x in fake])
    response = client.post(
        URL + "/analyze",
        data={
            "confirm": "yes",
            "task": json.dumps(data),
            "file": (io.BytesIO(picture()), "test.jpg"),
        },
    )
    row = response.json["data"]
    result = row["result"]
    assert result["status"] == "未命中"
    assert result["checks"][0]["facts"] == {**HELMET_FACTS, "未戴安全帽": 1}
    assert [t["bbox"] for t in result["targets"]] == [
        [450, 120, 510, 180],
        [120, 640, 180, 700],
    ]
    assert result["detailReview"] == {"tiles": 4, "requests": 5, "retries": 0}
    assert result["tokens"] == 500
    assert client.get(URL + "/records/" + str(row["id"])).json["data"] == row
    sizes = []
    for call in post.call_args_list:
        payload = call.kwargs["json"]
        assert payload["model"] == "vl"
        raw = payload["messages"][1]["content"][0]["image_url"]["url"]
        sizes.append(Image.open(io.BytesIO(base64.b64decode(raw.split(",")[1]))).size)
    assert sizes == [(400, 400)] + [(720, 720)] * 4


def test_invalid_json_retries_once_and_counts_tokens(monkeypatch):
    broken = Mock(
        status_code=200,
        json=lambda: {
            "choices": [{"message": {"content": '{"people":['}}],
            "usage": {"total_tokens": 35},
        },
    )
    post = zoom_post(
        monkeypatch, [broken, _provider_response({"people": [person(HAT)]})]
    )
    r = engine.analyze(picture(), detail_task())
    assert r["tokens"] == 135 and r["status"] == "命中"
    assert r["detailReview"] == {"tiles": 0, "requests": 2, "retries": 1}
    assert post.call_args_list[1].kwargs["json"]["temperature"] == 0
    post = zoom_post(monkeypatch, [_provider_response({"people": None}), broken])
    with pytest.raises(BadGateway):
        engine.analyze(picture(), detail_task())
    assert post.call_count == 2


@pytest.mark.parametrize("response", [Mock(status_code=429), engine.requests.Timeout()])
def test_detail_no_http_retry(monkeypatch, response):
    post = zoom_post(monkeypatch, [response])
    with pytest.raises(BadGateway):
        engine.analyze(picture(), detail_task())
    assert post.call_count == 1


def test_partial_tiles_cannot_erase_full_frame(monkeypatch):
    post = zoom_post(
        monkeypatch,
        [
            _provider_response({"people": [person([80, 120, 140, 200])]}),
            _provider_response({"people": []}),
            Mock(status_code=503),
        ],
    )
    r = engine.analyze(picture(), detail_task())
    assert post.call_count == 3 and r["status"] == "命中"
    assert r["detailReview"]["error"] and len(r["targets"]) == 1


@pytest.mark.parametrize("confirmed,expected", [([], "未命中"), ([1], "命中")])
def test_smoke_crop_requires_context(monkeypatch, confirmed, expected):
    first = {
        "checks": [
            {
                "code": engine.rules.FIRE,
                "facts": {"火焰来源": [], "烟雾来源": []},
                "evidence": "未发现",
            }
        ],
        "targets": [],
    }
    answers = [
        first,
        {"objects": []},
        {"objects": [person([500, 200, 600, 350], "独立烟雾")]},
        {"objects": []},
        {"objects": []},
        {"confirmed": confirmed},
    ]
    post = zoom_post(monkeypatch, [_provider_response(x) for x in answers])
    r = engine.analyze(picture(), detail_task(engine.rules.FIRE))
    assert post.call_count == 6 and r["status"] == expected
    assert len(r["targets"]) == len(confirmed)
    if confirmed:
        assert r["targets"][0]["bbox"] == [700, 120, 760, 210]
        assert r["checks"][0]["facts"]["烟雾来源"] == ["独立烟雾"]


def test_zoom_excludes_occluded_and_obeys_color_rule():
    scene = detail_task()["scenes"][0]
    scene["params"].update({"头部遮挡": "跳过该目标", "安全帽颜色": "黄色"})
    targets = engine.vl_detail.parse(
        {"people": [person(HAT, "颜色不符"), person(None, "无法判断")]}, True
    )
    obj = engine.vl_detail.people_result(targets, scene)
    assert len(obj["targets"]) == 1
    assert engine.rules.decide(scene, obj["checks"][0]["facts"])[0] == "命中"


@pytest.mark.parametrize(
    "decision, verdict",
    [("非头部", "未命中"), ("未戴", "命中"), ("不清楚", "无法判断")],
)
def test_zoom_isolated_violation_gets_context(monkeypatch, decision, verdict):
    full = {"people": [person([120, 120, 180, 180], "已戴安全帽")]}
    crop = {"people": [person([500, 500, 600, 600])]}
    answers = [full, crop, *([{"people": []}] * 3), {"center": decision}]
    zoom_post(monkeypatch, [_provider_response(x) for x in answers])
    r = engine.analyze(picture(), detail_task())
    assert r["detailReview"]["headCheck"] == decision
    assert r["status"] == verdict
    assert r["checks"][0]["facts"]["未戴安全帽"] == int(decision == "未戴")


def test_detail_review_uses_remaining_retry_and_budget(monkeypatch):
    first = {"people": [person(BODY, "已戴安全帽")]}
    answers = [first, {"invalid": 1}, {"boxes": [{"id": 1, "bbox": HAT}]}]
    zoom_post(monkeypatch, [_provider_response(x) for x in answers])
    r = engine.analyze(picture(), detail_task())
    assert r["detailReview"] == {"tiles": 0, "requests": 3, "retries": 1}
    assert r["tokens"] == 300 and r["boxReview"]["tokens"] == 200
    assert r["targets"][0]["bbox"] == HAT


def test_detail_respects_shared_timeout(monkeypatch):
    post = zoom_post(monkeypatch, [_provider_response({"people": []})])
    monkeypatch.setattr(
        engine, "time", SimpleNamespace(monotonic=Mock(side_effect=[0, 87]))
    )
    r = engine.analyze(picture(), detail_task())
    assert post.call_count == 1 and r["detailReview"]["error"]


def test_fire_fact_schema_retries_unknown_does_not(monkeypatch):
    facts = {"烟雾来源": ["无法判断"], "火焰来源": []}
    first = {
        "checks": [{"code": engine.rules.FIRE, "facts": None, "evidence": "缺失"}],
        "targets": [],
    }
    second = {
        "checks": [{"code": engine.rules.FIRE, "facts": facts, "evidence": "待核查"}],
        "targets": [],
    }
    post = zoom_post(
        monkeypatch,
        [_provider_response(x) for x in [first, second] + [{"objects": []}] * 4],
    )
    result = engine.analyze(picture(), detail_task(engine.rules.FIRE))
    assert post.call_count == 6 and result["status"] == "无法判断"
    assert result["detailReview"]["retries"] == 1


def test_tile_never_counts_seam_or_full_body_as_an_extra_head():
    d = engine.vl_detail
    assert d.project({"bbox": [0, 100, 200, 300]}, [400, 0, 1000, 600]) is None
    small = {"label": "未戴安全帽", "bbox": [410, 120, 460, 180]}
    body = {"label": "未戴安全帽", "bbox": [400, 120, 500, 800]}
    assert d.merge_people([body], [small], 1.5) == [small]
