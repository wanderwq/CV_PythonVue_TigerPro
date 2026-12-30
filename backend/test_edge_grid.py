"""Tests for the public model compiler. No weights or project credentials required."""
from pathlib import Path

import numpy as np
import pytest

from services import edge_grid


@pytest.mark.parametrize("height,width,count", [(384, 640, 5040), (480, 768, 7560), (640, 640, 8400)])
def test_all_stride_centers(height, width, count):
    centers, scales = edge_grid.grid(height, width)
    assert centers.shape == (1, 2, count)
    assert scales.shape == (1, 1, count)
    assert centers.dtype == scales.dtype == np.float32
    start = 0
    for stride in (8, 16, 32):
        stop = start + (height//stride)*(width//stride)
        assert np.all(scales[:, :, start:stop] == stride)
        assert centers[0, :, start].tolist() == [.5, .5]
        assert centers[0, :, start+width//stride].tolist() == [.5, 1.5]
        assert centers[0, :, stop-1].tolist() == [width//stride-.5, height//stride-.5]
        start = stop
    assert start == count


def test_only_pinned_models():
    names = [v[0] for k, v in edge_grid.GRAPHS.items() if edge_grid.supported(k)]
    assert sorted(names) == ["bm-ebike", "bm-people"]
    assert not edge_grid.supported("bm-people")
    with pytest.raises(ValueError, match="未核验"):
        edge_grid.convert(b"bm-ebike")


@pytest.mark.parametrize("key", ["bm-people", "bm-ebike"])
def test_real_graph_if_available(key):
    import onnx
    path = Path(__file__).parent / "uploads" / "models" / key / (key+".onnx")
    if not path.exists():
        pytest.skip("requires verified platform public model")
    raw = path.read_bytes()
    new = edge_grid.convert(raw)
    assert new == edge_grid.convert(raw)
    def weights(data):
        return {w.name: w.SerializeToString() for w in onnx.load_model_from_string(data).graph.initializer
                if not w.name.startswith("anchor")}
    assert weights(new) == weights(raw)
    with pytest.raises(ValueError):
        edge_grid.convert(raw[:-1])
