"""SE5 decoder and cascade regression checks, without weights or GPU."""
from types import SimpleNamespace

import numpy as np
import pytest

from services import se5_detection as se
from services.alert_engine import _matches_detection


def box(bbox, cls=0, score=.8):
    return dict(classId=cls, confidence=score, bbox=list(bbox))


def test_only_known_graphs(tmp_path):
    for key, labels in se.LABELS.items():
        assert se.GRAPHS[se.DIGESTS[key]][-1] == len(labels)
    path = tmp_path / "bm-boat.onnx"
    path.write_bytes(b"new weights")
    assert se.detector(path, se.BOAT) is None
    assert se.detector(path, "custom") is None
    assert not se.verified(tmp_path / "missing.onnx", se.BRIDGE)


def test_rgb_padding_projection_and_scores():
    img = np.full((4, 8, 3), (10, 20, 255), dtype=np.uint8)

    def run(_, feeds):
        v = feeds["images"]
        assert v.shape == (1, 3, 16, 16) and v.dtype == np.float32
        assert v[0, :, 4, 1] == pytest.approx([1, 20/255, 10/255])
        assert v[0, :, 3, 1] == pytest.approx([114/255]*3)
        return [np.array([[8, 8, 8, 4, .1, .72], [8, 8, 8, 4, .1, .43],
                          [8, 8, 8, 4, .9, .1], [9, 1, 5, 2, .9, .1]]).T[None]]
    session = SimpleNamespace(get_inputs=lambda: [SimpleNamespace(shape=(1, 3, 16, 16))], run=run)
    assert se._predict(session, img, .25, .4, (1,)) == [box([2, 1, 6, 3], 1, .72)]
    assert not se._predict(session, img, .8, .4, (1,))
    assert len(se._predict(session, img, .25, .4)) == 2


@pytest.mark.parametrize("hull,corroboration,positive", [(False, False, False), (True, False, True),
                                                       (False, True, True)])
def test_net_requires_evidence(hull, corroboration, positive):
    img = np.zeros((200, 300, 3), np.uint8)

    def run(key, frame, context=False):
        if key == se.BOAT:
            return [box([60, 40, 240, 160])] if hull else []
        if key == se.BRIDGE:
            return [box([100, 50, 200, 150])] if frame is img else []
        if context:
            return [box([110, 60, 210, 160], 1)] if corroboration else []
        assert key == se.NET and frame.shape[:2] == (120, 120)
        return [box([10, 20, 90, 90])]

    rows, info = se._cascade(se.NET, img, run, .35)
    assert bool(rows) == positive
    assert info["regions"] == int(positive)
    if rows:
        assert rows[0]["bbox"] == [100, 60, 180, 130]
        assert rows[0]["cropBox"] == [90, 40, 210, 160]


def test_weak_gangway_on_hull_is_insufficient():
    def run(key, frame, context=False):
        if key == se.BOAT:
            return [box([0, 0, 100, 100])]
        if key == se.BRIDGE:
            return [box([20, 20, 80, 70], score=.5)]
        assert context  # No minor crop without independent confirmation.
        return []
    assert not se._cascade(se.NET, np.zeros((100, 100, 3)), run, .35)[0]


def test_two_weak_gangways_do_not_escalate():
    def run(key, frame, context=False):
        if key == se.BOAT:
            return []
        assert key == se.BRIDGE or context
        return [box([20, 20, 80, 70], int(context), .31)]
    assert not se._cascade(se.NET, np.zeros((100, 100, 3)), run, .35)[0]


def test_missing_bridge_is_not_negative(monkeypatch):
    monkeypatch.setattr(se, "_session", lambda *args: None)
    monkeypatch.setattr(se, "verified", lambda *args: False)
    with pytest.raises(RuntimeError, match="舷梯"):
        se.Detector("example", se.NET).predict(np.zeros((3, 3, 3)), .25)


@pytest.mark.parametrize("key,target", [(se.NET, 0), ("bm-swimming", 0), ("bm-hotwork", 0),
                                         ("bm-fishing", 1)])
def test_auxiliary_classes_never_trigger(key, target):
    assert se.TARGETS[key] == (target,)


def test_dedup_and_class_aliases():
    rows = [box([0, 0, 50, 50]), box([2, 1, 50, 50], 1, .7)]
    assert len(se._nms(rows, .4, 100, shared=True)) == 1
    assert len(se._nms(rows, .4, 100)) == 2
    det = dict(className="未戴防毒面具", rawClassName="minor_protective_12")
    assert not _matches_detection(det, ["防毒面具"])
    assert _matches_detection(det, ["minor_protective_12"])
    assert _matches_detection(det, ["未戴防毒面具"])


def test_hatch_no_duplicate_recheck():
    img = np.zeros((200, 200, 3), np.uint8)

    def run(key, frame):
        assert frame is img
        if key == se.BOAT:
            return [box([10, 10, 190, 190])]
        return [box([30, 30, 80, 80], 1)]

    rows, info = se._cascade(se.HATCH, img, run, .4)
    assert len(rows) == 1 and info["regions"] == 0
