from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from services.annotation_reviews import ReviewConflict, attach_reviews, save_review


class AnnotationReviewTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = self.root / "raw/images/train/part.jpg"
        self.image.parent.mkdir(parents=True)
        self.image.write_bytes(b"photo")
        self.label = self.root / "raw/labels/train/part.txt"
        self.label.parent.mkdir(parents=True)
        self.label.write_text("0 0.5 0.5 0.2 0.2\n")
        self.body = dict(reason="疑似漏标", priority=True, resolved=False, version=0)

    def read(self):
        samples = [dict(stem="train:part", split="train", name="训练/part.jpg"),
                   dict(stem="val:part", split="val", name="验证/part.jpg")]
        attach_reviews(self.root, samples)
        self.assertNotIn("review", samples[1])
        return samples[0].get("review")

    def save(self, body):
        return save_review(self.root, "train:part", self.image, body)

    def test_resolve_and_reopen_without_label_changes(self):
        self.assertIsNone(self.read())
        self.assertEqual(list(self.root.iterdir()), [self.root / "raw"])
        before = self.label.read_bytes()
        first = self.save(self.body)
        self.assertEqual(self.read(), first)
        done = self.save(dict(first, resolved=True, note="已核实"))
        self.assertTrue(self.read()["resolved"])
        self.save(dict(done, resolved=False))
        self.assertEqual(self.read()["note"], "已核实")
        self.assertFalse(self.read()["resolved"])
        self.assertEqual(self.label.read_bytes(), before)
        self.assertEqual(self.image.read_bytes(), b"photo")

    def test_stale_write_and_same_name_replacement(self):
        first = self.save(self.body)
        with self.assertRaises(ReviewConflict):
            self.save(self.body)
        self.assertEqual(first, self.read())
        self.image.write_bytes(b"replacement")
        self.assertIsNone(self.read())
        with self.assertRaises(ReviewConflict):
            self.save(first)

    def test_invalid_review_creates_no_marker(self):
        for invalid in (None, {}, dict(reason="  "), dict(priority=1), dict(resolved=True),
                        dict(version=True), dict(note="a" * 501)):
            body = dict(self.body, **invalid) if invalid else invalid
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.save(body)
        self.assertIsNone(self.read())

    def test_belt_rule_is_draft_local_versioned_and_does_not_relabel(self):
        import hashlib
        import json
        from services.annotation_reviews import save_belt_rule
        before = self.label.read_bytes()
        with self.assertRaises(ValueError):
            save_belt_rule(self.root, dict(version=0, percent=31))
        geometry = [0, .3, .7, 1, .1, .9]
        digest = hashlib.sha256(self.image.read_bytes()).hexdigest()
        (self.root / ".coal-review.json").write_text(json.dumps({digest: geometry}))
        initial = self.save(self.body)
        samples = [dict(stem="train:part", split="train", name="训练/part.jpg")]
        self.assertEqual(attach_reviews(self.root, samples), dict(version=0, percent=30))
        self.assertEqual(samples[0]["belt"], geometry)
        for value in (0, True, -10, "30", 101, None, 10.2):
            with self.assertRaises(ValueError):
                save_belt_rule(self.root, dict(version=0, percent=value))
        saved = save_belt_rule(self.root, dict(version=0, percent=45))
        self.assertEqual(saved, dict(version=1, percent=45))
        self.assertEqual(attach_reviews(self.root, samples), saved)
        with self.assertRaises(ReviewConflict):
            save_belt_rule(self.root, dict(version=0, percent=15))
        with self.assertRaises(ReviewConflict):
            self.save(dict(initial, resolved=True, beltVersion=0))
        done = self.save(dict(initial, resolved=True, beltVersion=1))
        self.assertEqual(done["beltPercent"], 45)
        self.assertEqual(self.label.read_bytes(), before)
