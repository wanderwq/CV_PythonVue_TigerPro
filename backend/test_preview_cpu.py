"""Project-only P4 image previews must stay in the API's CPU budget."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from flask import Flask

from extensions import db
from models.project import BuildRun
from services import pipeline_preview as pp


def test_preview_respects_project_decoder_label_and_thread_budget(monkeypatch):
    import cv2
    import onnxruntime as ort
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
    db.init_app(app)
    factory = Mock()
    session = factory.return_value
    session.get_inputs.return_value = [SimpleNamespace(name="input_0", shape=[1, 3, 640, 640], type="tensor(float)")]
    session.get_outputs.return_value = [SimpleNamespace(shape=[1, 5, 8400], type="tensor(float)")]
    result = np.zeros([1, 5, 8400], dtype=np.float32)
    result[0, :, 0] = (320, 320, 160, 160, .92)
    session.run.return_value = [result]
    monkeypatch.setattr(ort, "InferenceSession", factory)
    permission = Mock(return_value=SimpleNamespace(id=1, digest="abc"))
    monkeypatch.setattr(pp, "require", permission)
    pp._image_session.cache_clear()
    with app.app_context():
        db.create_all()
        proof = dict(release=1, onnx="abc", decoder="yolo11-xywh")
        db.session.add(BuildRun(project=4, org=5, author=3, evidence=proof, state="ready",
                                plan=dict(data=dict(classes=["测试目标"]))))
        db.session.commit()
        params = dict(conf=.5, draw=False, model_key="release-1", iou=.7)
        graph = dict(nodes=dict(node=dict(type="detect.yolo", config=dict(releaseId=1))))
        model = {"node":("p4.onnx","release-1")}
        picture = cv2.imencode(".png", np.zeros([100, 200, 3], dtype=np.uint8))[1].tobytes()
        other = Mock(return_value={})
        pp._image_detector(7, graph, model, other)("p4.onnx", picture, **params)
        other.assert_called_once()
        factory.assert_not_called()
        for _ in range(2):
            predict = pp._image_detector(4, graph, model, other)
            row, = predict("p4.onnx", picture, **params)["detections"]
            assert row == dict(classId=0, className="测试目标", confidence=.92, bbox=[75,25,125,75])
        assert permission.call_count == 3
        factory.assert_called_once()
        opts = factory.call_args.args[1]
        assert opts.intra_op_num_threads == opts.inter_op_num_threads == 1
        assert factory.call_args.kwargs["providers"] == ["CPUExecutionProvider"]
        assert set(session.run.call_args.args[1]) == {"input_0"}
        session.get_outputs.return_value[0].shape = [1, 1]
        with pytest.raises(ValueError):
            pp._image_session("changed.onnx", "new", ("目标",))
    pp._image_session.cache_clear()
