import numpy as np
import pytest

from extensions import db
from models.ai_model import AiModel
from models.camera import Camera
from models.pipeline import AiPipeline
from services import smart_application as smart
from services.eva_operations import track_filter
from test_project_workspace import template_test, workspace  # noqa: F401 - pytest fixtures


@pytest.mark.parametrize(
    "phrase,rule",
    [
        ("同一艘散货船在区域里连续出现 30 秒就提醒我", "dwell"),
        ("渔船进入码头", "enter"),
        ("出现人员", "appear"),
        ("检测到自行车", "appear"),
        ("客船驶入", "enter"),
        ("人员停留", "dwell"),
        ("汽车停留2分钟", "dwell"),
        ("卡车闯入区域", "enter"),
        ("行人走进来", "enter"),
        ("发现集装箱船", "appear"),
        ("出现矿石船", "appear"),
        ("出现普通货船", "appear"),
        ("出现汽车和行人", None),
        ("禁止逆行", None),
        ("船上烟火", None),
        ("帮我看一下", None),
        ("超过30秒或者60秒", None),
        ("进入并且离开", None),
        ("没有人员出现", None),
        ("静止30秒", None),
    ],
)
def test_intent(phrase, rule):
    result = smart.parse(phrase)
    assert result["rule"] == rule
    if rule is None:
        assert result["questions"]


def test_fallback(monkeypatch):
    monkeypatch.setattr(smart, "_extract", lambda *a, **kw: 1 / 0)
    assert smart.parse("汽车停留2分钟", True)["seconds"] == 120
    monkeypatch.setattr(smart, "_extract", lambda *a, **kw: {"rule": {}, "nodes": ["sink.http"]})
    assert smart.parse("有人", True)["rule"] == "appear"


def test_region_boundaries():
    state = {}

    def tick(t, x=5, tid=1, op="zone_dwell"):
        info = {}
        track_filter(
            op,
            {"seconds": 30},
            [{"bbox": [x, 1, x + 2, 3], "trackId": tid}],
            state,
            t,
            None,
            np.int32([[0, 0], [10, 0], [10, 10], [0, 10]]),
            info,
        )
        return info["observations"][0]

    for i in range(30):
        assert not tick(i)["hit"]
    assert tick(30)["hit"]
    assert not tick(31, 20)["hit"]
    assert tick(32)["seconds"] == 0
    assert tick(33, tid=2)["seconds"] == 0
    assert tick(37, tid=2)["seconds"] == 0
    state.clear()
    assert [tick(i, x, op="zone_enter")["hit"] for i, x in enumerate([4, 20, 4, 5])] == [
        False,
        False,
        True,
        False,
    ]


def test_smart_create_and_preview(template_test, monkeypatch):  # noqa: F811
    client, _user, url, _, _, frame = template_test
    db.session.add_all([Camera(name="机位", source="a.mp4"), AiModel(model_name="x", model_key="local")])
    db.session.commit()
    path = "/api/ai/pipeline/applications"
    cond = {
        "rule": "dwell",
        "label": "sample",
        "cameraId": 1,
        "modelId": 1,
        "seconds": 30,
        "conf": 0.4,
        "region": [[0, 0], [1, 0], [1, 1], [0, 1]],
    }
    data = {
        "name": "测试",
        "chip": "NVIDIA GPU",
        "templateId": "smart",
        "condition": cond,
        "previewOnly": True,
    }
    result = client.post(path, json=data)
    assert result.status_code == 200, result.json
    assert not AiPipeline.query.count()
    dag = result.json["data"]
    assert not any(n["type"].startswith("sink.") for n in dag["nodes"])
    import json
    from io import BytesIO

    image = client.post(
        "/api/ai/pipeline/preview",
        data={"dag": json.dumps(dag), "node": "n7", "file": (BytesIO(template_test[4]), "sample.jpg")},
    ).json["data"]
    assert image["candidateView"] and not image["boxes"]
    key = client.post(url, json={"mode": "video", "dag": dag}).json["data"]["id"]
    for i in range(31):
        resp = frame(key, node="n7", position=i)
        assert resp.status_code == 200, resp.json
        assert bool(resp.json["data"]["boxes"]) == (i == 30)
    data["previewOnly"] = False
    assert client.post(path, json=data).status_code == 200
    assert AiPipeline.query.one().current_version == 0
    for k, v in (("region", []), ("modelId", 34), ("cameraId", 34), ("seconds", -1), ("rule", "sink.http")):
        assert client.post(path, json=dict(data, condition=dict(cond, **{k: v}))).status_code == 400
    monkeypatch.setattr("security.has_perm", lambda u, perm: perm != "ai:model:list")
    assert client.post(path, json=data).status_code == 403
