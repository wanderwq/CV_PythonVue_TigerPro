"""Offshore smoke/fire asset and runtime checks without downloading weights."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from services import offshore_fire as fire


class OffshoreFireTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        paths = patch.multiple(
            fire, MODELS_ROOT=self.root, VIDEOS_ROOT=self.root, BACKEND_ROOT=self.root / "backend",
            BENCHMARK_JSON=self.root / "benchmark.json", FEEDBACK_JSON=self.root / "feedback.json",
        )
        paths.start()
        self.addCleanup(paths.stop)

    def weight(self, code="F5", key="relPath"):
        path = self.root / fire._model_entry(code)[key]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"fixture")
        return path

    def test_paths_match_assets_and_legacy_fallback(self):
        legacy = self.weight(key="fallbackPath")
        self.assertEqual(fire.resolve_model_path("F5"), legacy.resolve())
        primary = self.weight()
        assets = fire.list_assets()
        self.assertEqual(assets["defaultModel"], "F5")
        self.assertEqual([m["code"] for m in assets["models"] if m["exists"]], ["F5"])
        self.assertEqual(fire.resolve_model_path("F5"), primary.resolve())
        self.assertEqual(len({m["code"] for m in assets["models"]}), len(assets["models"]))
        with self.assertRaises(fire.OffshoreFireError):
            fire.resolve_model_path("F4")

    def test_video_keys_and_labels(self):
        videos = [v for v in fire.OFFSHORE_VIDEOS if v["key"].startswith("furg_")]
        self.assertEqual(len({v["filename"] for v in videos}), 6)
        self.assertEqual(sum(v["category"] == "positive" for v in videos), 3)
        self.assertEqual(fire._video_entry(fire.DEFAULT_VIDEO)["filename"], "car2.mp4")
        self.assertEqual(fire._fire_class_ids({0: "smoke", 1: "fire", 2: "other", 3: "fire hydrant"}), {0, 1})
        with self.assertRaises(fire.OffshoreFireError):
            fire.resolve_video_path("../car2.mp4")

    def test_field_presets_use_source_time_and_reject_cross_video_offsets(self):
        videos = [v for v in fire.OFFSHORE_VIDEOS if v.get("sampleStarts")]
        self.assertEqual(len(videos), 8)
        self.assertEqual(sum(len(v["sampleStarts"]) for v in videos), 23)
        for video in videos:
            self.assertEqual(fire._sample_start(video, None), video["sampleStarts"][0])
            self.assertEqual(video["sampleStarts"], sorted(set(video["sampleStarts"])))
        flare = fire._video_entry("sea_flare")
        self.assertEqual(fire._sample_start(flare, 71), 71)
        self.assertEqual(fire._sample_start(fire._video_entry(fire.DEFAULT_VIDEO), None), 0)
        for offset in (3, -1, True, "71", 1.5):
            with self.assertRaises(fire.OffshoreFireError):
                fire._sample_start(flare, offset)

    @patch.object(fire, "_preferred_device", return_value="cuda:0")
    def test_retry_same_frame_and_stay_on_cpu(self, _device):
        self.weight("F8")
        detector = fire._Detector("F8")
        self.assertEqual(detector.imgsz, 960)
        frame = object()
        with patch.object(detector, "_predict", side_effect=[RuntimeError("CUDA"), 1, 2]) as predict:
            with self.assertLogs(fire.__name__, level="WARNING"):
                self.assertEqual(detector.predict(frame), 1)
            self.assertEqual(detector.device, "cpu")
            self.assertTrue(detector.runtime_info()["cpuFallback"])
            self.assertEqual(detector.predict(frame), 2)
            self.assertEqual(predict.call_count, 3)
            self.assertTrue(all(call.args[0] is frame for call in predict.call_args_list))

    @patch.object(fire, "_preferred_device", return_value="cpu")
    def test_cpu_error_surfaces(self, _device):
        self.weight("F7")
        detector = fire._Detector("F7")
        self.assertEqual(detector.imgsz, 640)
        with patch.object(detector, "_predict", side_effect=RuntimeError("invalid model")) as predict:
            with self.assertRaisesRegex(RuntimeError, "invalid model"):
                detector.predict(object())
            predict.assert_called_once()


class SceneReviewTest(TestCase):
    def setUp(self):
        import numpy as np
        self.image = np.full((180, 320, 3), 190, dtype=np.uint8)
        self.zone = [0, 0, .5, .5]
        self.flame = {"label": "fire", "bbox": [40, 20, 120, 80]}

    def test_zone_validation(self):
        for zone in ([], [0, 0, True, .2], [0, 0, 1, 1], [0, 0, 1, .01],
                     [0, 0, 2, .1], [.3, 0, .2, .4], [0, 0, float("nan"), .4]):
            with self.subTest(zone=zone), self.assertRaises(ValueError):
                fire.SceneReview(zone)

    def test_zone_needs_confirmation_and_respects_other_objects(self):
        scene = fire.SceneReview(self.zone)
        inspect = lambda *boxes: scene.inspect(self.image, boxes)
        self.assertIsNone(inspect(self.flame))
        self.assertEqual(inspect(self.flame), "flare")
        self.assertIsNone(inspect(self.flame, dict(self.flame, label="smoke")))
        self.image[:] = 255
        self.assertIsNone(inspect(self.flame, dict(self.flame, bbox=[120, 0, 161, 80])))
        self.assertIsNone(inspect())
        self.assertIsNone(inspect())
        self.assertIsNone(inspect(self.flame))

    def test_fog_fragments_need_recent_layer(self):
        scene = fire.SceneReview()
        small = [{"label": "smoke", "bbox": [0, 0, 80, 40]}]
        broad = [{"label": "smoke", "bbox": [10, 0, 300, 115]}]
        for _ in range(2):
            self.assertIsNone(scene.inspect(self.image, small))
        self.assertIsNone(scene.inspect(self.image, broad))
        self.assertEqual(scene.inspect(self.image, small), "fog")
        self.assertIsNone(scene.inspect(self.image, broad + [self.flame]))
        self.image[40:100, 90:120] = (0, 80, 255)
        self.assertIsNone(scene.inspect(self.image, broad))

    def test_glare_and_warm_core(self):
        scene = fire.SceneReview()
        self.image[:] = 255
        edge = [dict(self.flame, bbox=[0, 20, 120, 80])]
        self.assertIsNone(scene.inspect(self.image, edge))
        self.assertEqual(scene.inspect(self.image, edge), "glare")
        self.assertIsNone(scene.inspect(self.image, [self.flame]))
        self.image[20:65, 80:120] = (0, 80, 255)
        self.assertIsNone(scene.inspect(self.image, edge))

    def test_reflections_must_be_scattered(self):
        scene = fire.SceneReview()
        self.image[:] = (160, 100, 70)
        water = [dict(self.flame, bbox=[20, 110, 280, 145])]
        for x in range(30, 266, 30):
            self.image[120:125, x:x+7] = 255
        self.assertIsNone(scene.inspect(self.image, water))
        self.assertEqual(scene.inspect(self.image, water), "reflection")
        self.image[125:140, 70:110] = 255
        self.assertIsNone(scene.inspect(self.image, water))

    def test_recheck_during_cooldown(self):
        decision = fire.ReviewDecision(3, 30, [-1, 2])
        self.assertEqual(decision.update(True, "flare", .4, .9), "review")
        self.assertIsNone(decision.update(False, "flare", .6, .9))
        self.assertIsNone(decision.update(False, None, .8, .9))
        self.assertEqual(decision.update(False, None, 1., .9), "escalated")
        self.assertIsNone(decision.update(False, None, 2., .9))
        self.assertEqual(decision.update(True, None, 31., .9), "alarm")
