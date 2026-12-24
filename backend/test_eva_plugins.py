"""Offline plugin contracts and regression checks. Never open a real camera or destination."""

import json
from collections import Counter
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from services import eva_io
from services import pipeline_runtime as rt
from services.eva_catalog import CATALOG, MODELS, REMOTE, config_for
from services.eva_operations import LINE_OPS, REGION_OPS, TRACK_OPS, formula, transform
from services.pipeline_graph import Graph, Packet
from services.pipeline_schema import NODE_TYPES, build_template, validate_dag

RECT = [[0, 0], [1, 0], [1, 1], [0, 1]]
LINE = [[0, 0.5], [1, 0.5]]


def frame():
    img = np.zeros((160, 240, 3), np.uint8)
    img[10:55, 10:120] = [255, 100, 120]
    return img


def predictions(*args, **kw):
    return {
        "detections": [
            dict(
                classId=0,
                className="person",
                text="姓名 张三123",
                bbox=[20, 20, 60, 60],
                points=[[20, 20, 0.9], [40, 30, 0.8]] * 9,
                confidence=0.9,
            ),
            dict(classId=1, className="car", bbox=[10, 10, 90, 90], confidence=0.85),
        ]
    }


def node(i, t, **cfg):
    return dict(id=i, type=t, config=cfg)


def pipeline(kind):
    nodes = [node("input", "source.image")]
    cfg = {}
    if kind in REGION_OPS | {"logic.roi", "logic.count", "logic.region_crop"}:
        cfg["region"] = RECT
    if kind in LINE_OPS | {"logic.cross"}:
        cfg["line"] = LINE
    if kind == "logic.classes":
        cfg["classes"] = ["person"]
    if kind == "source.rtsp":
        nodes[0] = node("input", kind, cameraId=1)
    if kind in ("logic.orient", "logic.relative_size"):
        nodes.append(node("belt", "logic.belt", sections=[[[0, 0], [0, 1]], [[1, 0], [1, 1]]]))
    if kind == "logic.belt":
        cfg["sections"] = [[[0, 0], [0, 1]], [[1, 0], [1, 1]]]
    if (
        kind not in ("logic.orient", "logic.belt", "logic.rotate")
        and kind not in MODELS
        and kind not in ("source.image", "source.rtsp", "detect.ocr", "logic.region_crop", "logic.resize")
        and not kind.startswith("detect.")
    ):
        nodes.append(node("det", "detect.yolo"))
    if kind in TRACK_OPS | {"logic.cross"}:
        nodes.append(node("track", "track.bytetrack"))
    if kind in ("output.image", "sink.http", "sink.zmq"):
        nodes.append(node("json", "logic.result"))
    if not kind.startswith("source."):
        nodes.append(node("target", kind, **cfg))
    if kind in ("logic.region_crop", "logic.crop", "logic.resize", "logic.orient", "logic.rotate"):
        nodes.append(node("inner", "detect.yolo"))
    if kind not in ("logic.result", "output.image") and not kind.startswith("sink."):
        nodes.append(node("out", "logic.result"))
    return dict(nodes=nodes, edges=[[a["id"], b["id"]] for a, b in zip(nodes, nodes[1:])])


def run(dag):
    norm = validate_dag(dag)
    graph = Graph(norm, {k: (k, k) for k in norm["detectIds"]})
    sess = rt.PipelineSession("offline", 1, 1, 1, norm, "", None, graph=graph, trial=True)
    img = frame()
    try:
        for n in range(2):
            rt._tick(sess, cv2.imencode(".jpg", img)[1].tobytes(), img, 10 + n, predictions, True)
        json.dumps(sess.stats)
        return graph
    finally:
        graph.close()


def test_inventory():
    assert Counter(m["section"] for m in CATALOG.values()) == {"输入": 2, "推理": 13, "后处理": 62, "输出": 6}
    assert set(CATALOG) <= set(NODE_TYPES)
    assert len(set(v["label"] for v in CATALOG.values())) == len(CATALOG)


@pytest.mark.parametrize("kind", CATALOG)
def test_component_offline(kind, monkeypatch):
    # Simulate weights only. Exercise the real graph engine and each downstream handler.
    if kind in MODELS | {"detect.ocr"} and kind != "detect.yolo":
        monkeypatch.setattr(eva_io, "predict", lambda *a: predictions()["detections"])
    monkeypatch.setattr(eva_io, "remote", lambda *a: pytest.fail("preview made external request"))
    g = run(pipeline(kind))
    k = "input" if kind.startswith("source.") else "target"
    assert k in g.outputs
    if kind in REMOTE:
        assert "skipped" in g.metrics[k]
    if kind == "output.image":
        assert g.outputs[k].image.startswith(b"\xff\xd8")
    if kind == "logic.split":
        assert len(g.outputs[k].boxes) == 4
    if kind == "logic.extract":
        assert g.outputs[k].boxes[0]["text"] == "123"


def test_template_and_network_guard(monkeypatch):
    dag = build_template("application")
    g = run(dag)
    assert len(g.outputs["result"].report) == 2
    assert g.outputs["report"].image
    monkeypatch.delenv("EVA_SERVICES", raising=False)
    with pytest.raises(ValueError, match="别名"):
        eva_io.preflight(g.norm)
    with pytest.raises(ValueError):
        config_for("sink.http", dict(service="http://invalid"))
    monkeypatch.setenv(
        "EVA_SERVICES", json.dumps({"example": {"type": "sink.http", "url": "https://example.invalid"}})
    )
    with pytest.raises(ValueError):
        eva_io.service("logic.zoom", "example")
    sent = []
    monkeypatch.setattr(eva_io, "post_http", lambda entry, data, read: sent.append(data))
    eva_io.remote("sink.http", {"service": "example"}, g.outputs["report"], frame(), {}, 2, 1)
    assert len(sent[0]["targets"]) == 2 and sent[0]["image"]


def test_graph_filters_and_interval():
    p = Packet(predictions()["detections"])
    c = config_for("logic.result", dict(interval=1, trigger=True))
    state = {}
    eva_io.output("logic.result", c, p, frame(), state, 1, [], False)
    assert not p.ready
    state["trigger"].set()
    p = Packet(predictions()["detections"])
    eva_io.output("logic.result", c, p, frame(), state, 2, [], False)
    assert p.report and not state["trigger"].is_set()
    state["trigger"].set()
    eva_io.output("logic.result", c, p, frame(), state, 2.1, [], False)
    assert not p.ready and state["trigger"].is_set()


def test_restricted_expression():
    for bad in ("open('x')", "a.b", "w**100", "[x]", "(lambda:1)()", "0 if x else 1"):
        with pytest.raises(ValueError):
            formula(bad)
    p = Packet(predictions()["detections"])
    q = transform("logic.python", {"expression": "w*h"}, p, frame(), {}, 0, {})
    assert q.boxes[0]["value"] == 1600


def test_temporal_rules():
    state = {}

    def tick(x, now):
        p = Packet([dict(trackId=1, bbox=[x, 20, x + 20, 40])])
        return transform(
            "logic.zone_dwell",
            dict(seconds=2, region=[[0, 0], [0.5, 0], [0.5, 1], [0, 1]]),
            p,
            frame(),
            state,
            now,
            {},
        ).boxes

    assert not tick(20, 1)
    assert tick(20, 3)[0]["seconds"] == 2
    assert not tick(150, 4) and not tick(20, 5)
    p = Packet()
    state = {}
    transform("detect.diff", dict(area=5, delta=25), p, frame(), state, 1, {})
    assert not p.boxes
    transform("detect.diff", dict(area=5, delta=25), p, np.zeros_like(frame()), state, 2, {})
    assert p.boxes[0]["bbox"] == [10, 10, 120, 55]


def test_multitile_coordinates_and_suppression():
    img = np.zeros((320, 620, 3), np.uint8)
    pieces = eva_io.tiles(
        [(eva_io.encoded(img), 0, 0, 1, 1, None)], dict(tiled=True, tileSize=320, overlap=0.1)
    )
    assert [p[1] for p in pieces] == [0, 288, 300]
    sample = predictions()["detections"][0]
    assert eva_io.suppress([sample, dict(sample, confidence=0.3)], 0.45) == [sample]


def test_predict_outputs(monkeypatch):
    import sys

    results = SimpleNamespace(
        probs=None,
        boxes=[SimpleNamespace(cls=[0], conf=[0.81], xyxy=np.array([[1, 2, 3, 4]]))],
        names={0: "sample"},
        obb=None,
        masks=None,
        keypoints=None,
    )
    model = SimpleNamespace(predict=lambda *a, **kw: [results])
    monkeypatch.setitem(
        sys.modules,
        "inference",
        SimpleNamespace(_get_model=lambda path: model, _yolo_predict_kwargs=lambda **kw: kw),
    )

    def infer(kind):
        return eva_io.predict(kind, "mock", eva_io.encoded(frame()), {}, "m", None, 0.3)

    with pytest.raises(ValueError):
        infer("detect.pose")
    results.keypoints = SimpleNamespace(data=np.array([[[1.0, 2.0, 0.8]]]))
    assert infer("detect.pose")[0]["points"] == [[1.0, 2.0, 0.8]]
    results.masks = SimpleNamespace(xy=[np.array([[1.0, 1.0], [2.0, 2.0]])])
    assert "contour" in infer("detect.segment")[0]
    results.probs = SimpleNamespace(top1=0, top1conf=0.75)
    assert infer("detect.classify")[0]["confidence"] == 0.75
