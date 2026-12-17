"""Regression checks for checkpoint selection and restart protection."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from services.training import (
    _update_job_metrics,
    normalize_train_hyperparams,
    resume_checkpoint,
    validate_resume_state,
)


class TrainingResumeTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = SimpleNamespace(id=7, total_epochs=100)
        self.run = self.root / "training/runs/7/train_7"
        self.last = self.run / "weights/last.pt"
        self.last.parent.mkdir(parents=True)
        self.last.write_bytes(b"fixture")
        self.csv = self.run / "results.csv"
        self.csv.write_text("epoch,time\n69,300\n70,400\n")
        self.yaml = self.root / "data.yaml"
        self.ckpt = dict(epoch=69, optimizer={"state": {1: {}}}, ema=object(),
                         train_args=dict(data=str(self.yaml), save_dir=str(self.run), epochs=100))

    def test_missing_losses_preserve_other_columns_and_completed_progress(self):
        self.csv.write_text("epoch,val/box_loss,val/cls_loss,val/dfl_loss,mAP50\n"
                            "4,nan,inf,-inf,0.62\n")
        self.job.progress = 100
        self.job.set_metrics = lambda metrics: setattr(self.job, "metrics", metrics)
        _update_job_metrics(self.job, self.run)
        self.assertEqual(self.job.progress, 100)
        expected = {"epoch": 4, "val/box_loss": None, "val/cls_loss": None,
                    "val/dfl_loss": None, "mAP50": 0.62}
        self.assertEqual(self.job.metrics, {"latest": expected, "history": [expected]})

    def test_only_last_for_this_job_is_accepted(self):
        self.assertEqual(resume_checkpoint(self.job, self.root), (self.last, 70))
        self.last.rename(self.last.with_name("best.pt"))
        with self.assertRaises(ValueError):
            resume_checkpoint(self.job, self.root)

    def test_missing_or_finished_history_is_rejected(self):
        for history in ("", "epoch,time\n100,520\n"):
            self.csv.write_text(history)
            with self.assertRaises(ValueError):
                resume_checkpoint(self.job, self.root)

    def test_compatible_checkpoint_required(self):
        validate_resume_state(self.ckpt, 70, self.yaml, self.run, 100)
        for change in (dict(epoch=-1), dict(epoch=68), dict(optimizer=None),
                       dict(optimizer={"state": {}}), dict(ema=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_resume_state({**self.ckpt, **change}, 70, self.yaml, self.run, 100)
        for key, value in (("data", "/other.yaml"), ("save_dir", "/other"), ("epochs", 90)):
            wrong = dict(self.ckpt, train_args={**self.ckpt["train_args"], key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_resume_state(wrong, 70, self.yaml, self.run, 100)

    def test_workers_and_no_resume_via_new_job_payload(self):
        for payload, count in [({}, 8), ({"workers": 0}, 0), ({"workers": 99}, 16),
                               ({"device": "cpu", "workers": 8}, 0)]:
            hp = normalize_train_hyperparams({"device": "0", "resumeEpoch": 70, **payload})
            self.assertEqual(hp["workers"], count)
            self.assertNotIn("resumeEpoch", hp)
