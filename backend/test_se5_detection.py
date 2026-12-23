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


def _scene_frame(monkeypatch, key, ids, score=.8):
    detector = object.__new__(se.Detector)
    detector.key = key
    detector.session = SimpleNamespace(get_providers=lambda: ["CPUExecutionProvider"])

    def predict(session, frame, threshold, overlap, allow):
        return [box([10, 5, 25, 20], cid, score) for cid in ids if not allow or cid in allow]

    monkeypatch.setattr(se, "_predict", predict)
    if key in se.cascade.WORKFLOWS:
        # Test the raw channel contract separately from the real spatial filters.
        monkeypatch.setattr(se, "_cascade", lambda k, image, run, iou: (run(k, image), {}))
    frame = np.zeros((32, 32, 3), np.uint8)
    frame[0, 0] = 1  # A dark frame with detail must still reach the model.
    return detector.predict(frame, .25)[0]


def test_blank_frame_is_inconclusive(monkeypatch):
    monkeypatch.setattr(se, "_session", lambda *args: SimpleNamespace(get_providers=lambda: ["CPUExecutionProvider"]))
    model = se.Detector("example", "bm-banners")
    for value in (0, 114, 255):
        rows, meta = model.predict(np.full((32, 32, 3), value, np.uint8), .25)
        assert not rows and "无法判断" in meta["review"]


def test_dark_frame_with_detail_outside_the_sample_is_not_blank():
    img = np.zeros((128, 128, 3), np.uint8)
    img[111, 111] = 1
    assert not se._uniform_frame(img)


def test_tensor_matches_original_rgb_normalization_for_views():
    source = np.random.default_rng(42).integers(0, 256, (8, 18, 3), dtype=np.uint8)
    image = source[:, 1:17]
    actual, _, _, _ = se._prepare(image, 16, 16)
    expected = np.full((16, 16, 3), 114, np.uint8)
    expected[4:12] = image
    np.testing.assert_array_equal(actual, expected[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32)/255)


def _rule(classes):
    return dict(id=917, ruleKey="se5-check", ruleType="class_presence", name="测试",
                config=dict(classes=classes, consecutive_frames=1, min_confidence=.2))


@pytest.mark.parametrize("key", sorted(se.SCENES))
def test_original_channel_order_and_alarm_floor(monkeypatch, key):
    from services import alert_engine as ae
    from services.kyeeai_profiles import profile

    scene = se.SCENES[key]
    assert profile({"sha256": se.DIGESTS[key]})["names"] == list(scene.labels)
    assert len(scene.labels) == len(scene.floors)
    for cid, (label, floor) in enumerate(zip(scene.labels, scene.floors)):
        rows = _scene_frame(monkeypatch, key, [cid], floor or .95)
        if cid not in se.TARGETS.get(key, range(len(scene.labels))):
            assert rows == []
            continue
        assert rows[0]["className"] == label
        assert rows[0]["alarmEligible"] == (floor is not None)
        for name in (label, rows[0]["rawClassName"]):
            assert bool(ae._condition_met(_rule([name]), rows)) == (floor is not None)
        if floor:
            assert not ae._condition_met(_rule([label]), _scene_frame(monkeypatch, key, [cid], floor-.001))


def test_se5_context_masks_and_status(monkeypatch):
    assert not _scene_frame(monkeypatch, "bm-ebike", [1, 2, 3])
    assert not _scene_frame(monkeypatch, "bm-corridor-heap", [1])
    rows = _scene_frame(monkeypatch, "bm-ele-hxq", [0, 1])
    assert [(r["className"], r["alarmEligible"]) for r in rows] == [
        ("呼吸器正常", False), ("呼吸器异常", True)]
    assert not _scene_frame(monkeypatch, "bm-conveyor-move", [0])[0]["alarmEligible"]


def test_video_confirmation_is_per_source_and_channel(monkeypatch):
    from services import alert_engine as ae
    rule = _rule(["电动车", "动火作业", "可燃物"])
    bike = _scene_frame(monkeypatch, "bm-ebike", [0])
    hot = _scene_frame(monkeypatch, "bm-flammable", [0])
    fuel = _scene_frame(monkeypatch, "bm-flammable", [1])
    def fire(t, rows, source="se5-video-test"):
        return bool(ae.evaluate_rules([rule], rows, source, now_ts=1000+t))
    try:
        assert [fire(t, bike) for t in (0, 1, 2)] == [False]*3
        assert not fire(3, [])
        assert not fire(4, bike)
        assert not fire(5, bike, "se5-video-other")
        assert not fire(6, bike)
        assert fire(7, bike)
        assert not fire(8, bike)
        assert not fire(33, bike)
        assert not fire(35, bike)
        assert not fire(36, bike)
        assert fire(37, bike)
        assert not fire(40, hot)
        assert not fire(41, hot)
        assert not fire(42, fuel)
        assert not fire(43, fuel)
        assert fire(45, fuel)
        assert ae.evaluate_rules([rule], bike, "se5-image-test", source_type="image")
    finally:
        for source in ("se5-video-test", "se5-video-other", "se5-image-test"):
            ae.reset_runtime(source)


def test_scene_defaults_respect_explicit_rule_cooldown(monkeypatch):
    from services import alert_engine as ae
    rule = _rule(["横幅"])
    rows = _scene_frame(monkeypatch, "bm-banners", [0])
    src = "se5-banner-test"
    try:
        assert [bool(ae.evaluate_rules([rule], rows, src, now_ts=t))
                for t in (100, 109, 110)] == [True, False, True]
        rule["config"]["cooldown_sec"] = 50
        assert not ae.evaluate_rules([rule], rows, src, now_ts=125)
        assert ae.evaluate_rules([rule], rows, src, now_ts=160)
    finally:
        ae.reset_runtime(src)


def test_preview_heads_expose_labels_without_enabling_new_alarm_channels():
    assert set(se.cascade.WORKFLOWS) <= se.REVIEW_ONLY <= set(se.SCENES)
    for key in se.REVIEW_ONLY - se.cascade.WORKFLOWS.keys():
        assert all(floor is None for floor in se.SCENES[key].floors)
    assert se.LABELS["bm-ele-jdx"] == ("接地线状态·通道0", "接地线状态·通道1")
    assert len(se.LABELS["bm-wire-multi-defect"]) == 18


def test_preview_detections_can_be_replayed_but_do_not_trigger_live_rules(monkeypatch):
    from services import alert_engine as ae
    from services.se5_replay import Replay

    key = se.cascade.CLASSROOM
    rows = _scene_frame(monkeypatch, key, [1])
    assert rows[0]["reviewOnly"] is True
    replay = Replay(key)
    rule = _rule(["举手", "横幅"])
    source = "trial-model"
    try:
        for t in range(3):
            replay.observe(rows, {}, t, t)
            assert not ae.evaluate_rules([rule], rows, source, now_ts=t)
        assert replay.stats()["eventCount"] == 1
        assert not ae.active_overlay_style([rule], rows)
        assert not ae.evaluate_rules([rule], rows, source, source_type="image")
        stable = _scene_frame(monkeypatch, "bm-banners", [0])
        assert ae.evaluate_rules([rule], rows + stable, source, source_type="image")
    finally:
        ae.reset_runtime(source)


def test_coal_review_requires_exact_artifact(tmp_path, monkeypatch):
    p = tmp_path / "sample.pt"
    p.write_bytes(b"sample")
    with pytest.raises(ValueError, match="校验"):
        se.detector(p, se.cascade.COAL)
    assert se.detector(p, "unrelated") is None
    monkeypatch.setattr(se, "_COAL_V6", se.hashlib.sha256(b"sample").hexdigest())
    assert isinstance(se.detector(p, se.cascade.COAL), se._CoalReview)
    p.write_bytes(b"replacement")
    with pytest.raises(ValueError, match="校验"):
        se.detector(p, se.cascade.COAL)


def test_coal_mirror_is_one_to_one_and_review_only(monkeypatch):
    review = se._CoalReview("stub")
    results = iter([[box([5, 4, 35, 19], score=.6), box([10, 5, 35, 20], score=.9)],
                    [box([65, 5, 90, 20])]])
    monkeypatch.setattr(review, "_run", lambda *_: (next(results), "cpu"))
    rows, info = review.predict(np.zeros((40, 100, 3), np.uint8), .25)
    assert [d["replayEligible"] for d in rows] == [False, True]
    assert info["reviewOnly"] and all(d["reviewOnly"] and not d["alarmEligible"] for d in rows)
    assert rows[1]["bbox"] == [10, 5, 35, 20]


def test_coal_low_score_skips_second_pass(monkeypatch):
    review = se._CoalReview("stub")
    once = iter([([box([1, 1, 3, 3], score=.31)], "cpu")])
    monkeypatch.setattr(review, "_run", lambda *_: next(once))
    rows, _ = review.predict(np.zeros((4, 4, 3), np.uint8), .25)
    assert not rows[0]["replayEligible"]
    with pytest.raises(ValueError):
        review.predict(None, float("nan"))
