"""Retarget two verified public detector grids for the SE7 square letterbox."""
import hashlib

if __package__:
    from .kyeeai_profiles import GRAPHS, SCENES
else:  # Standalone, isolated ONNX probe
    from kyeeai_profiles import GRAPHS, SCENES


def supported(digest):
    return GRAPHS.get(digest, (None,))[0] in ("bm-people", "bm-ebike")


def grid(height, width):
    import numpy as np
    centers, scales = [], []
    for stride in (8, 16, 32):
        y, x = np.mgrid[:height//stride, :width//stride]
        centers.append(np.stack((x, y)).reshape(2, -1) + .5)
        scales.append(np.full((1, x.size), stride))
    return tuple(np.concatenate(values, axis=1)[None].astype(np.float32) for values in (centers, scales))


def convert(raw):
    """Keep every learned parameter. Recompute positional tensors, never stretch the frame."""
    import numpy as np
    import onnx
    from onnx import numpy_helper as nh
    digest = hashlib.sha256(raw).hexdigest()
    if not supported(digest):
        raise ValueError("未核验的公共模型")
    key, width, height, classes = GRAPHS[digest]
    model = onnx.load_model_from_string(raw)
    graph = model.graph
    x, = graph.input
    y, = graph.output
    original = grid(height, width)
    for tensor, expected, target in (
        (x, [1, 3, height, width], [1, 3, 640, 640]),
        (y, [1, 4+classes, original[0].shape[-1]], [1, 4+classes, 8400]),
    ):
        dims = tensor.type.tensor_type.shape.dim
        if [d.dim_value for d in dims] != expected:
            raise ValueError("原模型维度不符")
        for dim, size in zip(dims, target):
            dim.dim_value = size
    for old, new in zip(original, grid(640, 640)):
        anchor, = (t for t in graph.initializer if tuple(t.dims) == old.shape)
        if not np.array_equal(nh.to_array(anchor), old):
            raise ValueError("检测中心或步长不符")
        anchor.CopyFrom(nh.from_array(new, anchor.name))
    # The spatial attention block flattens the stride-32 feature map, then restores it twice.
    h, w = height//32, width//32
    for index, old, new in ((30, [1, 2, 128, h*w], [1, 2, 128, 400]),
                            (32, [1, 128, h, w], [1, 128, 20, 20]),
                            (33, [1, 128, h, w], [1, 128, 20, 20])):
        node, = (n for n in graph.node if n.op_type == "Constant" and
                 n.output[0] == f"/Constant_{index}_output_0")
        tensor = node.attribute[0].t
        if nh.to_array(tensor).tolist() != old:
            raise ValueError("注意力层尺寸不符")
        tensor.CopyFrom(nh.from_array(np.array(new, dtype=np.int64), tensor.name))
    labels = (SCENES[key].labels if key == "bm-ebike" else
              ("人员", "people_1", "people_2", "people_3", "people_4"))
    for prop in model.metadata_props:
        if prop.key == "names":
            prop.value = repr(dict(enumerate(labels)))
        if prop.key == "imgsz":
            prop.value = "[640, 640]"
    onnx.checker.check_model(model)
    return model.SerializeToString()
