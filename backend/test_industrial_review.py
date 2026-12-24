from types import SimpleNamespace

import numpy as np
import pytest

from services import industrial_review as ir
from services import se5_cascade as sc
from services import se5_detection as se


IMAGE = np.zeros((200, 300, 3), np.uint8)
IMAGE[100, 100] = 255


def test_projection_excludes_seams_and_padding():
    project = ir._project
    assert project([10, 30, 50, 80], (0, 0, 300, 200), (0, 0, 300, 200),
                   True, 300, 200) == [250, 30, 290, 80]
    assert project([60, 40, 90, 60], (50, 30, 150, 100), (0, 0, 300, 200),
                   False, 300, 200) == [20, 20, 80, 60]
    assert project([45, 40, 90, 60], (50, 30, 150, 100), (0, 0, 300, 200),
                   False, 300, 200) is None
    assert project([1, 30, 50, 80], (0, 0, 100, 100), (50, 10, 100, 100),
                   False, 300, 200) is None


def test_original_results_and_blank_images_never_use_sidecar(monkeypatch):
    model = object.__new__(se.Detector)
    model.key = sc.LEVEL
    monkeypatch.setattr(ir, "supplement", lambda *args: pytest.fail("unexpected review"))
    model.predict = lambda *args: ([{"classId": 0}], {})
    assert se.predict_review(model, IMAGE, .25)[0] == [{"classId": 0}]
    model.predict = lambda *args: ([], {})
    assert not se.predict_review(model, np.zeros_like(IMAGE), .25)[0]
    model.key = sc.WIRE
    assert not se.predict_review(model, IMAGE, .25)[0]


def test_no_single_view_or_subthreshold_hits():
    def one_view(view):
        return [dict(bbox=[110, 60, 190, 140], confidence=.92)] * 2 if view is IMAGE else []
    assert not list(ir._candidates(sc.SLUDGE, IMAGE, one_view, .1))

    def both(view):
        return [dict(bbox=[110, 60, 190, 140], confidence=.75)] if view.shape == IMAGE.shape else []
    assert not list(ir._candidates(sc.LEVEL, IMAGE, both, .55))
    assert not list(ir._candidates(sc.SLUDGE, IMAGE, both, .8))
    assert list(ir._candidates(sc.SLUDGE, IMAGE, both, .25))


def test_auxiliary_is_labelled_and_never_eligible(tmp_path, monkeypatch):
    monkeypatch.setattr(ir, "DIRECTORY", tmp_path)
    model = SimpleNamespace(key=sc.SLUDGE)
    info = {"nms": .4}
    assert ir.supplement(model, IMAGE, .1, info) == []
    (tmp_path / (sc.SLUDGE + "-review.onnx")).write_bytes(b"invalid")
    with pytest.raises(ValueError, match="权重"):
        ir.supplement(model, IMAGE, .1, info)
    monkeypatch.setattr(se, "_load", lambda *args: SimpleNamespace(get_providers=lambda: ["test"]))
    monkeypatch.setattr(se, "_predict", lambda _, view, *args: [
        dict(bbox=[110, 60, 190, 140], confidence=.21)] if view.shape == IMAGE.shape else [])
    rows = ir.supplement(model, IMAGE, .1, info)
    assert len(rows) == 1 and rows[0]["className"] == "刮泥区候选"
    assert rows[0]["reviewOnly"] and not rows[0]["alarmEligible"] and not rows[0]["replayEligible"]
    assert not ir.supplement(model, IMAGE, .25, info)


def test_spacer_corroboration_does_not_bypass_insulator(monkeypatch):
    model = SimpleNamespace(key=sc.SPACER, session="spacer")
    monkeypatch.setattr(se, "verified", lambda *args: True)
    monkeypatch.setattr(se, "_session", lambda *args: "insulator")

    def predict(session, view, *args):
        dx, dy = (view.shape[1]-300)//2, (view.shape[0]-200)//2
        return [dict(bbox=[dx+25, dy+25, dx+260, dy+165], confidence=.84)]

    monkeypatch.setattr(se, "_predict", predict)
    assert ir.supplement(model, IMAGE, .25, {"nms": .4}) == []
    monkeypatch.setattr(se, "_predict", lambda session, *args:
                        [] if session == "insulator" else predict(session, *args))
    rows = ir.supplement(model, IMAGE, .25, {"nms": .4})
    assert len(rows) == 1 and rows[0]["viewCount"] == 3 and not rows[0]["alarmEligible"]
