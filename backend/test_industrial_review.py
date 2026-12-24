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


@pytest.fixture
def spacer(tmp_path, monkeypatch):
    monkeypatch.setattr(ir, "DIRECTORY", tmp_path)
    model = object.__new__(se.Detector)
    model.key = sc.SPACER
    model.predict = lambda *args: ([], {"nms": .4})
    return model


def test_spacer_video_verifies_weights_and_falls_back(spacer, tmp_path):
    review = ir.SpacerVideoReview(spacer)
    assert not review.stats()["enabled"]
    assert not review.predict(IMAGE, .25, 0)[0]
    (tmp_path / (sc.SPACER + "-video.onnx")).write_bytes(b"wrong")
    with pytest.raises(ValueError, match="权重"):
        ir.SpacerVideoReview(spacer)
    spacer.key = sc.LEVEL
    with pytest.raises(ValueError, match="间隔棒"):
        ir.SpacerVideoReview(spacer)


def test_spacer_video_tracks_are_local_and_never_interpolated(spacer, monkeypatch):
    from services.se5_replay import Replay

    review = ir.SpacerVideoReview(spacer)
    review.session = SimpleNamespace(get_providers=lambda: ["test"])
    monkeypatch.setattr(se, "verified", lambda *args: True)
    monkeypatch.setattr(se, "_session", lambda *args: "insulator")
    excluded = False
    box = [20, 40, 90, 90]

    def predict(session, image, threshold, *args):
        if (session == "insulator" and not excluded) or threshold > .7:
            return []
        # Return just the direct view for this test.
        if session != "insulator" and image is not IMAGE:
            return []
        return [dict(bbox=box, confidence=.7, classId=0)]

    monkeypatch.setattr(se, "_predict", predict)
    replay = Replay(sc.SPACER)
    for i in range(9):
        if i == 2:
            box = [180, 40, 250, 90]
        rows, info = review.predict(IMAGE, .25, i / 3)
        replay.observe(rows, info, i, i / 3)
        assert len(rows) == int(i >= 4)
    assert not replay.stats()["eventCount"]
    assert review.stats()["confirmedFrames"] == 5
    assert rows[0]["reviewOnly"] and not rows[0]["alarmEligible"] and not rows[0]["replayEligible"]
    assert not review.predict(IMAGE, .8, 3)[0]
    assert not review.predict(IMAGE, .25, 4)[0]
    assert not review.predict(IMAGE, .25, 5)[0]
    excluded = True
    assert not review.predict(IMAGE, .25, 6)[0]
    excluded = False
    assert not review.predict(IMAGE, .25, 7)[0]
    assert not review.predict(IMAGE, .25, 8)[0]
    assert not review.predict(np.zeros_like(IMAGE), .25, 9)[0]
    original = dict(classId=0, bbox=box, confidence=.65, se5Model=sc.SPACER)
    spacer.predict = lambda *args: ([original], {"nms": .4})
    assert not review.predict(IMAGE, .25, 10)[0]
    assert not review.predict(IMAGE, .25, 11)[0]
    assert review.predict(IMAGE, .25, 12)[0] == [original]
    excluded = True
    assert review.predict(IMAGE, .25, 13)[0] == [original]


def test_spacer_video_mirror_projection_and_confidence(spacer, monkeypatch):
    review = ir.SpacerVideoReview(spacer)
    review.session = object()
    monkeypatch.setattr(ir, "_exclude_insulators", lambda rows, image: rows)
    left, right = [25, 45, 70, 88], [230, 45, 275, 88]
    direct = []
    mirror = [dict(bbox=right, classId=0, confidence=.46)]

    def predict(session, frame, threshold, *args):
        return [dict(row) for row in (direct if frame is IMAGE else mirror) if row["confidence"] >= threshold]

    monkeypatch.setattr(se, "_predict", predict)
    assert not review._candidates(IMAGE, .25, .4)
    direct.append(dict(bbox=left, classId=0, confidence=.4))
    assert [d["bbox"] for d in review._candidates(IMAGE, .25, .4)] == [left]
    assert not review._candidates(IMAGE, .45, .4)
    direct.clear()
    mirror[0]["confidence"] = .72
    assert [d["bbox"] for d in review._candidates(IMAGE, .65, .4)] == [left]
    assert not review._candidates(IMAGE, .75, .4)
    mirror[0]["bbox"] = [30, 30, 180, 200]
    assert not review._candidates(IMAGE, .25, .4)
