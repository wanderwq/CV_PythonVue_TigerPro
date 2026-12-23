import numpy as np
import pytest

from services import alert_engine as ae
from services import se5_cascade as a
from services import se5_detection as se
from services.se5_replay import Replay


def box(b=(20, 20, 50, 50), i=0, conf=.9, **kw):
    return dict(bbox=list(b), classId=i, confidence=conf, **kw)


def event(key=a.CLASSROOM, channel=1, **kw):
    return box(i=channel, se5Model=key, className=se.SCENES[key].labels[channel],
               alarmEligible=True, **kw)


def test_cover_projection_and_two_views():
    image = np.zeros((200, 250, 3), np.uint8)

    def detect(k, frame):
        if k == a.LID:
            return [box([100, 50, 200, 150], 1)]
        if frame is image:
            return [box([114, 60, 180, 129]), box([10, 5, 50, 40])]
        assert frame.shape[:2] == (130, 130)
        return [box([29, 25, 95, 94])]

    rows, info = a.cascade(a.COVER, image, detect, .4)
    assert info["rawCount"] == 2 and len(rows) == 1
    assert rows[0]["parentIndex"] == 0 and rows[0]["bbox"] == [114, 60, 180, 129]


def test_ambiguous_equipment_and_one_head_per_pupil():
    people = [box([0, 0, 60, 100]), box([40, 0, 100, 100])]
    assert not a.associate([box([45, 50, 55, 70])], people)
    assert len(a.associate([box(), box()], [box()], unique=True)) == 1


@pytest.mark.parametrize("key", [a.COVER, a.ROPE, a.LAMP])
def test_no_parent_is_not_a_violation(key):
    rows, info = a.cascade(key, np.zeros((90, 90, 3)), lambda k, im: [box()] if k == key else [], .4)
    assert rows == [] and info["regions"] == 0 and info["review"]


def test_vehicle_mask_and_screen_veto():
    image = np.full((128, 180, 3), 165, dtype=np.uint8)
    assert not a.cascade(a.ROAD, image, lambda k, im: [box()], .4)[0]
    rows, _ = a.cascade(a.SCREEN, image, lambda k, im: [box(i=1), box(conf=.8)], .4)
    assert len(rows) == 1 and rows[0]["alarmEligible"] is False


def test_crowded_classroom_projects_tiles_and_suppresses_cut_boxes():
    im = np.zeros((400, 800, 3), np.uint8)
    def detect(k, frame):
        if k == a.HEAD:
            return [box([x, 260, x+20, 280]) for x in (10, 60, 120, 170, 240, 380)]
        if frame is im:
            return []
        return [box([80, 100, 140, 170], 1), box([0, 0, 520, 260], 1)]
    rows, info = a.cascade(a.CLASSROOM, im, detect, .4)
    assert info["tileCount"] == 4
    assert sorted(r["bbox"] for r in rows if "parentBox" in r) == [[80, 240, 140, 310], [360, 240, 420, 310]]
    assert all(r["alarmEligible"] is False for r in rows if "parentBox" not in r)


def test_video_tracks_split_and_rearm():
    rule = dict(id=82, ruleType="class_presence", name="举手",
                config=dict(classes=["举手"], consecutive_frames=2))
    src = "se5-a-test"
    def run(t, *rows):
        return ae.evaluate_rules([rule], list(rows), src, now_ts=t, source_type="video")
    try:
        first, second = event(trackId=1), event(trackId=2)
        assert not run(0, first) and not run(1, second)
        assert run(2, second) and not run(3, second)
        assert not run(4) and not run(5, second)
        assert not run(8, second) and not run(6, first)
        assert run(7, first)
    finally:
        ae.reset_runtime(src)


def test_stationary_anchor_and_cooldown():
    r = Replay(a.ROAD)
    for i in range(15):
        r.observe([event(a.ROAD, 0, b=(2*i, 0, 2*i+15, 15))], {}, i, i)
    assert r.stats()["eventCount"] == 0
    for i in range(15, 87):
        r.observe([] if i == 26 else [event(a.ROAD, 0)], {}, i, i)
    assert [e["sec"] for e in r.stats()["events"]] == [25, 85]


def test_replay_does_not_synthesize_violations_or_persist():
    r = Replay(a.LAMP)
    for i in range(8):
        r.observe([dict(event(a.LAMP, 0), alarmEligible=False)], dict(rawCount=2), i, i)
    assert not r.stats()["events"] and r.stats()["rawBoxes"] == 16
    assert not r.stats()["targets"]


def test_vest_alone_is_not_a_harness_and_other_person_cannot_supply_buckle():
    img = np.zeros((120, 220, 3), np.uint8)

    def run(k, frame):
        if k == a.PEOPLE:
            return [box([0, 0, 100, 120]), box([120, 0, 220, 120])]
        if frame is img:
            return [box([5, 10, 90, 100], 2), box([120, 10, 205, 100], 2), box([30, 60, 45, 70], 3)]
        return []

    rows, _ = a.cascade(a.ROPE, img, run, .4)
    assert [(r["classId"], r["parentIndex"]) for r in rows] == [(2, 0), (3, 0)]


def test_nested_eva_crop_preserves_head_in_source_pixels(monkeypatch):
    from services.pipeline_graph import Graph, Packet
    from services import eva_io
    graph = object.__new__(Graph)
    graph.models = {"node": ("weights", a.CLASSROOM)}
    graph.thresholds = {}
    graph.norm = {"nodes": {"node": {"config": {}, "type": "detect.general"}}}
    parent = {"detectionId": "person", "bbox": [100, 50, 500, 450]}
    packet = Packet([])
    packet.crops = [(b"crop", 100, 50, 2, 2, parent)]
    monkeypatch.setattr(eva_io, "predict", lambda *args: [
        event(parentBox=[22, 25, 42, 40], cropBox=[10, 5, 60, 80])])
    out = graph.infer("node", packet, b"", None).boxes[0]
    assert out["bbox"] == [140, 90, 200, 150]
    assert out["associationBox"] == [144, 100, 184, 130]
    assert out["parentBox"] == parent["bbox"]
    assert out["cropBox"] == [120, 60, 220, 210]


@pytest.mark.parametrize("key", sorted(a.PREVIEWS))
def test_offline_candidates_require_repeat_evidence_and_never_alarm(key):
    replay = Replay(key)
    confidence, duration, interval = a.PREVIEWS[key]
    assert key in se.REVIEW_ONLY and all(x is None for x in se.SCENES[key].floors)
    info = dict(rawCount=0, localCount=2)
    candidate = event(key, 0, conf=confidence, reviewOnly=True, replayEligible=True)
    candidate["alarmEligible"] = False
    candidate["viewCount"] = 2
    for i in range(12):
        replay.observe([dict(candidate, replayEligible=False)], info, i, i)
    assert not replay.stats()["events"]
    for i in range(12, 36):
        replay.observe([candidate], info, i, i)
    result = replay.stats()
    assert result["previewOnly"] and result["eventCount"] == 1
    assert result["events"][0]["sec"] == 12+max(duration, 2)
    assert result["eligibleBoxes"] == 24 and result["localBoxes"] == 72
    assert result["interval"] == interval
    rule = dict(id=832, ruleType="class_presence", name="预览",
                config=dict(classes=[candidate["className"]], consecutive_frames=1))
    source = "offline-" + key
    try:
        for i in range(15):
            assert not ae.evaluate_rules([rule], [candidate], source, now_ts=150+i, source_type="video")
    finally:
        ae.reset_runtime(source)


def test_vehicle_continuity_and_stationary_time_are_not_shared():
    r = Replay(a.ACCIDENT)
    car = event(a.ACCIDENT, 0, reviewOnly=True, replayEligible=True, viewCount=2,
                parentBox=[0, 0, 50, 50])
    for i in range(10):
        r.observe([car], {}, i, i)
    other = dict(car, parentBox=[50, 0, 100, 50])
    r.observe([other], {}, 10, 10)
    r.observe([], {}, 11, 11)
    for i in range(12, 22):
        r.observe([other], {}, i, i)
    assert not r.stats()["events"]
    r.observe([other], {}, 22, 22)
    assert r.stats()["events"][0]["start"] == 12
    for i in range(23, 35):
        r.observe([car], {}, i, i)
    assert r.stats()["eventCount"] == 1


@pytest.mark.parametrize("key", [a.ACCIDENT, a.PICKUP, a.PHOTO])
def test_without_parent_even_an_existing_box_is_not_an_event(key):
    img = np.zeros((240, 320, 3), np.uint8)
    rows, info = a.cascade(key, img, lambda k, f: [box()] if k == key else [], .4)
    assert not rows and info["rawCount"] == 1 and info["review"]


def test_multiple_crops_from_same_view_or_different_person_are_not_support():
    first = box(parentIndex=0, cropBox=[10, 10, 100, 100])
    second = dict(first, parentIndex=1, cropBox=[0, 0, 120, 120])
    assert len(a._views(first, [first, dict(first), second, dict(second, classId=1)])) == 1
    assert len(a._views(first, [first, dict(second, parentIndex=0)])) == 2


def test_tiles_reject_internal_cuts_and_project_to_source():
    img = np.zeros((240, 320, 3), np.uint8)
    hits, used = [], [(0, 0, 320, 240)]
    regions = [((40, 20, 180, 220), "局部"), ((40, 20, 180, 220), "重复")]
    a._inspect_crops(a.KIT, img, lambda k, f: [box(), box([0, 10, 16, 52])], regions, hits, used, 2)
    assert len(used) == 2 and len(hits) == 1
    assert hits[0]["bbox"] == [60, 40, 90, 70]


def test_aid_kit_single_logo_cannot_confirm_box():
    img = np.zeros((320, 320, 3), np.uint8)
    rows, _ = a.cascade(a.KIT, img, lambda k, f: [box([30, 30, 46, 46])], .4)
    assert rows == []


def test_associated_pickup_uses_source_coordinates_in_two_views():
    img = np.zeros((300, 300, 3), np.uint8)

    def run(k, frame):
        if k == a.PEOPLE:
            return [box([50, 50, 200, 200])]
        if frame is img:
            return [box([80, 80, 125, 125])]
        return [box([45, 45, 90, 90])] if frame.shape[:2] == (180, 180) else []

    rows, info = a.cascade(a.PICKUP, img, run, .4)
    assert info["parentCount"] == 1 and len(rows) == 1
    assert rows[0]["viewCount"] == 2 and rows[0]["replayEligible"]
    assert not rows[0]["alarmEligible"] and rows[0]["parentIndex"] == 0


def test_kit_near_field_padding_maps_back_and_excludes_outside():
    img = np.zeros((400, 800, 3), np.uint8)

    def run(k, view):
        assert k == a.KIT
        t, l = (view.shape[0]-300)//2, (view.shape[1]-600)//2
        return [box([l+150, t+75, l+450, t+225]), box([l-5, t+5, l+10, t+30])]

    rows = list(a._kit_context(img, run))
    assert len(rows) == 2 and len(a._views(rows[0], rows)) == 2
    assert all(r["bbox"] == [200, 100, 600, 300] for r in rows)


def test_spacer_suppresses_insulator_and_tiny_shapes(monkeypatch):
    img = np.zeros((240, 320, 3), np.uint8)
    monkeypatch.setattr(a, "_industrial_regions", lambda *args: [])
    monkeypatch.setattr(a, "_inspect_crops", lambda *args: None)

    def run(k, view):
        if k == a.INSULATOR:
            return [box([19, 18, 51, 50])]
        return [box(), box([80, 80, 93, 110]), box([120, 120, 180, 175])]

    rows, _ = a.cascade(a.SPACER, img, run, .4)
    assert [r["bbox"] for r in rows] == [[120, 120, 180, 175]]
    assert not rows[0]["replayEligible"]


def test_wire_must_have_three_views_and_clear_edges(monkeypatch):
    img = np.zeros((240, 320, 3), np.uint8)
    monkeypatch.setattr(a, "_industrial_regions", lambda *args: [])
    def crops(key, image, run, windows, rows, used, budget):
        for i in range(2):
            rows.extend([box([0, 20, 100, 60], cropBox=[0, 0, 150+i, 180]),
                         box([30, 120, 180, 156], cropBox=[0, 0, 245+i, 230])])
    monkeypatch.setattr(a, "_inspect_crops", crops)
    rows, _ = a.cascade(a.WIRE, img, lambda *args: [box([0, 20, 100, 60]), box([30, 120, 180, 156])], .4)
    assert len(rows) == 1 and rows[0]["bbox"][0] == 30 and rows[0]["viewCount"] == 3
