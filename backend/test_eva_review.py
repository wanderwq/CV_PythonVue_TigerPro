"""EVA review and branch isolation. Synthetic inputs, no weights or external service."""

import json

import cv2
import numpy as np
import pytest
from services import eva_review as rv
from services.eva_catalog import config_for
from services.pipeline_graph import Graph, Packet
from services.pipeline_schema import validate_dag


def box(rect, score, c="a"):
    return dict(bbox=rect, confidence=score, className=c)


def process(kind, items, **kw):
    packet = Packet(items)
    info = {}
    rv.apply(kind, config_for(kind, kw), packet, info)
    json.dumps(info, allow_nan=False)
    return info["review"]


def test_nested_boundary_strict_scores_and_class():
    def run(s=0.7, t=0.9, c="a", **kwargs):
        items = [box([0, 0, 20, 10], s), box([12, 0, 22, 10], t, c)]
        process(rv.NESTED, items, **kwargs)
        return items[0]["nestedReview"]

    assert run()["coverage"] == 0.8
    assert run(scoreGap=0.20)["route"] == "review"
    assert run(scoreGap=0.21)["route"] == "clear"
    assert run(t=0.7)["route"] == "clear"
    assert run(c="b")["route"] == "clear"
    assert run(c="b", sameClass=False)["route"] == "review"
    assert run(areaRatio=2.1)["route"] == "clear"
    assert run(containment=0.81)["route"] == "clear"


def test_nested_only_best_witness_and_invalid():
    items = [box([2, 2, 4, 4], 0.7), box([1, 1, 9, 9], 0.5), box([3, 3, 6, 6], 0.9), box([1, 2, 1, 2], 0.8)]
    info = process(rv.NESTED, items)
    assert info["counts"] == {"clear": 2, "review": 2}
    assert info["rows"][1]["innerIndex"] == 3
    assert process(rv.NESTED, [])["rows"] == []


def test_grade_limits_and_truncation():
    items = [box([0, 0, 4, 4], s) for s in (0.9, 0.5, 0.4999, None, 1.1, float("nan"), True)]
    r = process(rv.BANDS, items)
    assert r["counts"] == dict(high=1, medium=1, low=1, review=4)
    more = process(rv.BANDS, [box([0, 0, 4, 4], 0.7) for _ in range(40)])
    assert len(more["rows"]) == 32 and more["counts"]["medium"] == 40


def dag():
    def node(i, k, **c):
        return dict(id=i, type=k, config=c)

    nodes = [
        node("in", "source.image"),
        node("det", "detect.yolo", conf=0.1),
        node("nest", rv.NESTED),
        node("band", rv.BANDS),
        node("all", "logic.result"),
    ]
    edges = [["in", "det"], ["det", "nest"], ["nest", "band"], ["band", "all"]]
    for parent, group in (("nest", rv.NESTED), ("band", rv.BANDS)):
        for port in list(rv.PORTS[group])[1:]:
            key = parent + "_" + port
            nodes.append(node(key, "output.image", render=True))
            edges.append(dict(source=parent, target=key, sourceHandle="out-" + port, targetHandle="target"))
    return dict(nodes=nodes, edges=edges)


@pytest.mark.parametrize("bad", ["tie", "inverse", "input", "bounds", "port", "prefix"])
def test_invalid(bad):
    d = dag()
    if bad in ("tie", "inverse"):
        d["nodes"][3]["config"] = dict(medium=0.8, high=0.8 if bad == "tie" else 0.5)
    if bad == "input":
        d["edges"][1] = ["in", "nest"]
        d["edges"].append(["det", "all"])
    if bad == "bounds":
        d["nodes"][2]["config"] = dict(containment=0)
    if bad in ("port", "prefix"):
        d["edges"][-1]["sourceHandle"] = "out-no" if bad == "port" else "medium"
    with pytest.raises(ValueError):
        validate_dag(d)


def test_routing_is_exclusive_and_resets():
    norm = validate_dag(json.loads(json.dumps(dag())))
    g = Graph(norm, {"det": ("fake", "dummy")})
    img = np.zeros((180, 200, 3), np.uint8)
    items = [
        box([0, 0, 60, 60], 0.91),
        box([10, 10, 30, 30], 0.98),
        box([70, 10, 80, 50], 0.5),
        box([110, 15, 150, 55], 0.3),
    ]

    def tick(now):
        return g.tick(
            cv2.imencode(".png", img)[1].tobytes(),
            img,
            now,
            lambda *a, **kw: dict(detections=items),
            lambda k, t, p: p,
            True,
        )

    try:
        assert len(tick(10)) == 4
        out = g.outputs
        assert "nestedReview" not in out["det"].boxes[0]
        assert "confidenceBand" not in out["nest"].boxes[0]
        assert [b["confidenceBand"]["route"] for b in out["all"].report] == [
            "review",
            "high",
            "medium",
            "low",
        ]
        for k, n in [
            ("nest_clear", 3),
            ("nest_review", 1),
            ("band_review", 1),
            ("band_high", 1),
            ("band_medium", 1),
            ("band_low", 1),
        ]:
            assert len(out[k].boxes) == n and out[k].image and out[k].report is None
        assert out["band_high"].boxes[0]["confidence"] == 0.98
        for k in ("nest", "band"):
            assert rv.preview(norm["nodes"][k]["type"], out[k], img).any()
        assert not img.any()
        json.dumps(g.metrics)
        tick(10.01)
        assert not g.outputs["band_review"].ready
        items.clear()
        assert tick(11) == []
        assert not any(g.metrics["band"]["review"]["counts"].values())
        assert g.outputs["band_high"].boxes == []
    finally:
        g.close()
