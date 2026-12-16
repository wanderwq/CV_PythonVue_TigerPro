import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import wave

from PIL import Image

from services import workshop


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = SimpleNamespace(id=12, status="0", version="1", model_key="demo", file_path="models/demo.pt")
        self.weights = self.root / self.model.file_path
        self.weights.parent.mkdir()
        self.weights.write_bytes(b"weights")
        self.rev = workshop.fingerprint(self.root, self.model)
        out = BytesIO()
        Image.new("RGB", (1200, 800)).save(out, "JPEG")
        self.image = out.getvalue()
        self.result = {"count": 2, "imageBase64": base64.b64encode(self.image).decode()}

    def publish(self, **kwargs):
        workshop.publish(self.root, self.model, self.result, 0.25, self.rev, **kwargs)

    def read(self, part="info"):
        return workshop.read(self.root, self.model, part)

    def test_only_curated_examples_retain_input(self):
        self.assertIsNone(self.read())
        self.publish(sample=self.image)
        self.assertTrue(self.read()["hasSample"])
        self.assertEqual(self.read("sample"), self.image)
        self.publish()
        self.assertFalse(self.read()["hasSample"])
        self.assertIsNone(self.read("sample"))
        self.assertEqual(self.read("result"), self.image)
        with Image.open(BytesIO(self.read("thumb"))) as thumb:
            self.assertLessEqual(thumb.width, 640)
        self.assertIsNone(self.read("../info.json"))

    def test_audio_and_task_caption_are_optional_and_versioned(self):
        stream = BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(32000))
        workshop.publish_example(self.root, self.model, self.image, self.rev,
                                 caption="合成音频", note="测试", audio=stream.getvalue())
        self.assertEqual(self.read()["caption"], "合成音频")
        self.assertIsNone(self.read()["count"])
        self.assertTrue(self.read()["hasAudio"])
        self.assertEqual(self.read("audio"), stream.getvalue())
        with self.assertRaises(ValueError):
            workshop.publish_example(self.root, self.model, self.image, self.rev, caption="测试", audio=b"bad")
        self.assertIsNone(self.read("sample"))
        self.model.version = "new"
        self.assertIsNone(self.read("audio"))

    def test_stale_disabled_and_deleted(self):
        self.publish()
        self.model.status = "1"
        self.assertIsNone(self.read())
        self.model.status = "0"
        self.model.version = "2"
        self.assertIsNone(self.read("result"))
        self.model.version = "1"
        self.weights.write_bytes(b"replacement")
        self.assertIsNone(self.read())
        with self.assertRaises(ValueError):
            self.publish()
        self.weights.unlink()
        self.assertIsNone(self.read())

    def test_no_hits_do_not_replace_existing_example(self):
        self.publish()
        self.result["count"] = 0
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.read()["count"], 2)
