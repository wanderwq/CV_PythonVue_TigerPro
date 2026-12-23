import json
import tempfile
import unittest
from types import SimpleNamespace

from services import image_detection as det


class ImageDetectionTests(unittest.TestCase):
    def setUp(self):
        self.ship = SimpleNamespace(id=2, job_name="船舶检测", dataset=None)
        self.opts = det.defaults_for(self.ship)
        self.hit = [1, 2, 31, 32, .71, 2]
        self.weak = [1, 2, 31, 32, .171, 1]

    def test_no_extra_passes(self):
        calls = []

        def predict(size, conf):
            calls.append((size, conf))
            return [self.hit] if size == 480 else []

        self.assertEqual(det.select_boxes(predict, self.opts), ([0], [], [960, 480], 0))
        self.assertEqual(calls, [(960, .25), (480, .25)])

    def test_optional_class_agnostic_deduplication(self):
        def predict(*args):
            return [self.weak[:4]+[.51, 1], self.hit, [60, 1, 100, 40, .60, 3]]
        self.assertEqual(det.select_boxes(predict, self.opts), ([1, 2], [], [960], 1))
        self.opts["crossClass"] = False
        self.assertEqual(det.select_boxes(predict, self.opts), ([1, 2, 0], [], [960], 0))

    def test_last_pass_only_and_thresholds(self):
        self.opts.update(mainSize=800, fallbackSizes=[416, 512])
        calls = []

        def predict(size, conf):
            calls.append((size, conf))
            return [self.weak]
        self.assertEqual(det.select_boxes(predict, self.opts), ([], [0], [800, 416, 512], 0))
        self.assertEqual(calls, [(800, .25), (416, .25), (512, .15)])
        self.opts["showSuspects"] = False
        self.assertEqual(det.select_boxes(predict, self.opts)[:2], ([], []))
        self.assertEqual(calls[-1], (512, .25))

    def test_low_score_cannot_leak_into_detections(self):
        def predict(size, conf):
            return [self.weak, self.hit] if size == 640 else []
        self.assertEqual(det.select_boxes(predict, self.opts), ([1], [], [960, 480, 640], 0))

    def test_settings_scoped_persistent_and_request_override(self):
        model = SimpleNamespace(id=2, model_name="通用检测", model_key="demo", file_path="test.pt",
                                task="object-detection", library="ultralytics")
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(det.load(root, model)["mode"], "standard")
            custom = dict(self.opts, mainSize=832)
            det.save(root, self.ship, custom)
            self.assertEqual(det.load(root, self.ship), custom)
            self.assertEqual(det.load(root, model)["mode"], "standard")
            preview = det.for_request(root, self.ship, {"inferenceOptions": json.dumps(self.opts)})
            self.assertEqual(preview["mainSize"], 960)
            self.assertEqual(det.load(root, self.ship), custom)
            model.file_path = "test.onnx"
            self.assertIsNone(det.load(root, model))
            with self.assertRaises(ValueError):
                det.save(root, model, custom)

    def test_validation(self):
        for bad in [dict(confidence=float("nan")), dict(suspectConfidence=.25),
                    dict(fallbackSizes=[480, 480]), dict(mainSize=480), dict(mainSize=808),
                    dict(mode="all"), dict(iou=0), dict(showSuspects="false"), dict(device=0),
                    dict(fallbackSizes=[]), dict(fallbackSizes=[320, 416, 640, 800])]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                det.validate({**self.opts, **bad})


if __name__ == "__main__":
    unittest.main()


def test_fixed_image_shape_and_nms(tmp_path, monkeypatch):
    import cv2
    import numpy as np
    from unittest.mock import Mock

    weight = tmp_path / "best.pt"
    weight.touch()
    img = cv2.imencode(".jpg", np.zeros((64, 128, 3), dtype=np.uint8))[1].tobytes()
    model = Mock(task="detect")
    model.predict.return_value = [SimpleNamespace(boxes=SimpleNamespace(data=np.empty((0, 6))))]
    load = Mock(return_value=model)
    monkeypatch.setattr(det, "_load_pt", load)
    opts = det.validate(dict(det.DEFAULTS, mode="fixed", mainSize=640, confidence=.5, iou=.4))
    result = det.smart_predict(weight, img, opts, draw=False)
    assert result["count"] == result["suspectCount"] == 0
    assert result["inference"]["sizes"] == [640]
    assert model.predict.call_count == 1
    assert model.predict.call_args.kwargs == dict(imgsz=640, conf=.5, iou=.4, rect=False, verbose=False)
    assert load.call_args.args[-1] == "fixed"
    det.smart_predict(weight, img, dict(det.DEFAULTS, mode="smart"), draw=False)
    assert load.call_args.args[-1] == "smart"
    assert "rect" not in model.predict.call_args.kwargs


def test_stability_matches_same_class_once_per_probe_and_rescales():
    import cv2
    import numpy as np
    raw = cv2.imencode(".png", np.full((100, 100, 3), 100, np.uint8))[1].tobytes()
    result = dict(detections=[dict(classId=c, bbox=[0, 0, 20, 20], confidence=.6) for c in [0, 0, 1]])
    seen = []

    def predict(data):
        img = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
        seen.append((img.shape[0], int(img[0, 0, 0])))
        side = img.shape[0] // 5
        return dict(detections=[dict(classId=0, bbox=[0, 0, side, side])])

    det.check_stability(raw, result, predict)
    assert seen == [(100, 75), (80, 112)]
    assert result["stability"] == dict(repeated=1, partial=0, missed=2, probes=2)
    assert result["detections"][-1]["reviewMatches"] == 0
    assert all(r["confidence"] == .6 for r in result["detections"])
    empty = dict(detections=[])
    det.check_stability(raw, empty, predict)
    assert empty["stability"]["probes"] == 0 and len(seen) == 2
