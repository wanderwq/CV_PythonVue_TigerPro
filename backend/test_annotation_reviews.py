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
