"""Offline graph tests. No database, stream, weights or external outputs."""

import io
import json
from unittest.mock import patch

import cv2
import numpy as np
import pytest
from services import eva_geometry as geo
from services.eva_catalog import config_for
from services.pipeline_graph import Graph, Packet
from services.pipeline_schema import validate_dag

HORIZONTAL = [[[0, 0], [0, 1]], [[1, 0], [1, 1]]]
FRAME = np.zeros((100, 200, 3), dtype=np.uint8)
FRAME[10:40, 30:70] = (15, 180, 220)


def chain(*steps):
    steps = [("source.image", {}), *steps, ("logic.result", {})]
    nodes = [{"id": str(i), "type": k, "config": c} for i, (k, c) in enumerate(steps)]
    return validate_dag({"nodes": nodes, "edges": [[str(i), str(i + 1)] for i in range(len(nodes) - 1)]})


def tick(graph, detect):
    graph.tick(cv2.imencode(".png", FRAME)[1].tobytes(), FRAME, 1, detect, lambda k, t, p: p, True)
    json.dumps(graph.metrics)


@pytest.mark.parametrize("angle", [-180, -90, -34.5, 0, 25, 90, 180])
def test_roundtrip(angle):
    out, m = geo._warp(FRAME, angle)
    if angle % 90 == 0:
        np.testing.assert_array_equal(out, np.rot90(FRAME, int(angle / 90)))
    xy = geo._points([[30, 10], [70, 40]], m)
    det = {"bbox": [0, 0, out.shape[1], out.shape[0]], "points": [[*p, 0.8] for p in xy]}
    assert geo.remap(det, geo.View(np.linalg.inv(m), 200, 100))
    np.testing.assert_allclose(det["points"], [[30, 10, 0.8], [70, 40, 0.8]], atol=1e-7)


def test_auto_align_restore_and_show_each_stage():
    norm = chain(
        (geo.BELT, {"sections": HORIZONTAL}),
        (geo.ROTATE, {"angle": -90}),
        (geo.ORIENT, {}),
        ("detect.yolo", {}),
        (geo.SIZE, {"policy": "筛选"}),
    )
    graph = Graph(norm, {"4": ("fake", "sample")})

    def detect(_, data, **kw):
        np.testing.assert_array_equal(cv2.imdecode(np.frombuffer(data, np.uint8), 1), np.rot90(FRAME))
        return {
            "detections": [
                {
                    "bbox": [10, 130, 40, 170],
                    "className": "big_coal",
                    "classId": 0,
                    "confidence": 0.8,
                    "points": [[10, 170, 0.9]],
                    "contour": [[40, 130]],
                    "cropBox": [10, 130, 40, 170],
                }
            ]
        }

    try:
        tick(graph, detect)
        assert graph.outputs["4"].frame is None
        assert graph.outputs["4"].boxes[0].get("relativeSize") is None
        row = graph.outputs["6"].report[0]
        assert row["bbox"] == row["cropBox"] == [30, 10, 70, 40]
        assert row["points"] == [[30, 10, 0.9]] and row["contour"] == [[70, 40]]
        assert row["relativeSize"]["decision"] == "通过" and row["relativeSize"]["percent"] == 30
        assert graph.metrics["5"]["passCount"] == 1
        for key in ["1", "2", "3", "5"]:
            assert geo.preview(norm["nodes"][key]["type"], graph.outputs[key], FRAME).size
    finally:
        graph.close()


def test_region_and_rotation():
    norm = chain(
        ("logic.region_crop", {"region": [[0.1, 0.1], [0.6, 0.1], [0.6, 0.8], [0.1, 0.8]]}),
        (geo.ROTATE, {"angle": -90}),
        ("detect.yolo", {}),
    )
    graph = Graph(norm, {"3": ("fake", "fake")})

    def detect(_, data, **kw):
        width = cv2.imdecode(np.frombuffer(data, np.uint8), 1).shape[1]
        return {"detections": [{"bbox": [width - 30, 10, width - 10, 50]}]}

    try:
        tick(graph, detect)
        assert graph.outputs["3"].boxes[0]["bbox"] == [30, 20, 70, 40]
    finally:
        graph.close()


def test_size_rules_and_clipping():
    p = Packet(belt=np.array(HORIZONTAL) * [200, 100])
    p.boxes = [
        {"bbox": [10, 20, 40, 20 + h], "className": k}
        for h, k in (
            (5, "外来物"),
            (5, "big_coal"),
            (31, "big_coal"),
            (48, "煤流异物"),
            (36, "big_coal"),
            (80, "big_coal"),
        )
    ]
    info = {}
    geo.measure(p, FRAME, config_for(geo.SIZE, {"policy": "筛选", "margin": 2}), info)
    assert len(p.boxes) == 2
    assert [q["relativeSize"]["decision"] for q in p.measured] == [
        "通过",
        "低于阈值",
        "待复核",
        "待复核",
        "通过",
        "待复核",
    ]
    assert info["reviewCount"] == 3
    assert p.boxes[0]["relativeSize"]["percent"] == 5


def test_taper_and_oblique():
    belt = np.array([[[0, 20], [0, 80]], [[100, 10], [100, 90]], [[200, 0], [200, 100]]])
    assert geo.section_at(belt, [50, 50])[2] == pytest.approx(70)
    assert geo.section_at(belt, [100, 50])[2] == pytest.approx(80)
    assert geo.section_at(belt, [100, 5]) is None
    sloped = np.array([[[10, 30], [30, 10]], [[70, 90], [90, 70]]])
    assert geo.section_at(sloped, [50, 50])[2] == pytest.approx(800**0.5)


@pytest.mark.parametrize(
    "pairs",
    [
        [],
        HORIZONTAL[:1],
        [[[0, 0], [0, 1]], [[1, 1], [1, 0]]],
        [[[0, 0], [0, 1]], [[1, 0], [2, 1]]],
        [[[0, 0], [0, 1]], [[1, 0], [1, float("nan")]]],
    ],
)
def test_invalid_sections(pairs):
    with pytest.raises(ValueError):
        chain((geo.BELT, {"sections": pairs}))


@pytest.mark.parametrize(
    "steps",
    [
        [(geo.ORIENT, {})],
        [(geo.SIZE, {})],
        [("detect.yolo", {}), (geo.SIZE, {})],
        [(geo.ROTATE, {"angle": 190}), ("detect.yolo", {})],
        [(geo.BELT, {"sections": HORIZONTAL}), ("detect.yolo", {}), (geo.SIZE, {"percent": 0})],
        [(geo.BELT, {"sections": HORIZONTAL}), ("detect.yolo", {}), (geo.SIZE, {"sizeLabels": "外来物"})],
    ],
)
def test_invalid_pipeline(steps):
    with pytest.raises(ValueError):
        chain(*steps)


def test_measurement_labels_stay_visible_on_overlapping_boxes():
    taken = []
    for box in [(158, 211, 324, 474), (170, 211, 252, 385), (630, 3, 640, 42)]:
        rect = geo._caption(box, "46.2%", (640, 640), taken)
        x, y, r, b = rect
        assert 0 <= x < r <= 640 and 0 <= y < b <= 640
        for left, top, right, bottom in taken:
            assert x >= right or y >= bottom or r <= left or b <= top
        taken.append(rect)


def test_template_preview_nodes():
    from services.pipeline_preview import Preview
    from services.pipeline_runtime import PipelineSession

    norm = chain((geo.BELT, {"sections": HORIZONTAL}), (geo.ORIENT, {}), ("detect.yolo", {}), (geo.SIZE, {}))
    item = Preview.__new__(Preview)
    item.mode = "image"
    item.graph = Graph(norm, {"3": ("fake", "demo")})
    item.session = PipelineSession("test", 0, None, 0, norm, "", None, graph=item.graph, trial=True)
    try:
        with patch(
            "inference.detect_image",
            return_value={"detections": [{"bbox": [10, 130, 40, 170], "className": "煤流异物"}]},
        ):
            for key in ("1", "2", "3", "4"):
                item.graph.state.clear()
                result = item.process(key, io.BytesIO(cv2.imencode(".png", FRAME)[1].tobytes()))
                assert result["image"] and result["nodes"]["4"]["reviewCount"] == 1
                json.dumps(result)
    finally:
        item.graph.close()
