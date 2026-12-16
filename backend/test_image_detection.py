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
