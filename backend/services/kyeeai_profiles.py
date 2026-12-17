"""Verified BM1684 1.0.71 detection graphs. Never identify a graph by its editable source label."""
# SHA-256 of the original adapted ONNX -> (model key, width, height, class channels)
GRAPHS = {
    "7f9364c77189bccdc0eb4d82c254f725f3c88b3f5cf351d0d396f0d9433f88fc": ("bm-animal-v2", 960, 544, 11),
    "95038b856ba4a09148e58440584b53070150674e377c7b86a13f7ba583aa3873": ("bm-behavior", 256, 256, 5),
    "746a2548e632c3e6069fb115105d44b9609a02ba07e5b85b0b14d7403348d9f2": ("bm-behavior-v2", 224, 224, 5),
    "1e9f999db26904cd78303d2d0ecaf8ff3c47dc89cec3186ce3e1fcd7afd9419f": ("bm-climb", 832, 480, 3),
    "350654f8861235cf7b5613cc0d802b4be5fd9e80b668fdaa443bbadae54b9317": ("bm-falldown-det", 768, 448, 2),
    "c63d7b554f8a39f3634d02667f710d4f2b2368da6c4f111b276934652b0d6ec0": ("bm-feijdc", 768, 448, 9),
    "b499d3daa0be3c51992d5d94eb6d6c45bcab8fffa5613a585c348770c40bccfb": ("bm-fighting", 768, 448, 1),
    "67aec920e58f24623567abb35b3d16a6f7b53ba26b0ba75c2eeb30077e667f10": ("bm-fire", 768, 448, 2),
    "5c84c7dcc980f315d019eebc0697bea284a18851589db3b0fff58a96fa08df55": ("bm-head", 640, 384, 1),
    "c149b36cfa3833cec3116f3e3e66f52dda5cf93024a5f86ba6d7330d9bad9702": ("bm-mask", 832, 480, 12),
    "58da05bb9aa8d53318b85e0ac0478a32d5f60da6ce5f2e08241adbf6a371789d": ("bm-minor-helmet", 224, 224, 3),
    "889f8896a95e19b22308b055bef9d1cffa04b913c88d0d359861cc6b9bfb3e1c": ("bm-people", 640, 384, 5),
    "2b14ee313a43aed81e73d5968057c1c48ffc4e4df53056482a44959b08c57fae": ("bm-sleeping-det", 768, 448, 6),
}

FRAMEWORK = "kyeeai-head"


def profile(details):
    graph = GRAPHS.get(details.get("sha256"))
    if graph:
        key, width, height, count = graph
        return dict(key=key, width=width, height=height, count=count, names=[])
    return details.get("headProfile")


def configure(job, data, base, meta):
    classes = meta["dataset"]["classes"]
    if not classes or len(classes) > base["count"] or any(not isinstance(c, str) or not c.strip() for c in classes):
        raise ValueError(f"请使用有 1 至 {base['count']} 个有效类别的检测数据集")
    if len(set(classes)) != len(classes):
        raise ValueError("请先合并重复类别")
    channels = data.get("channelMap")
    if not isinstance(channels, list) or len(channels) != len(classes) or any(
            type(i) is not int or not -1 <= i < base["count"] for i in channels):
        raise ValueError("请按数据集类别依次指定原通道编号，未知时选新建（-1）")
    existing = [i for i in channels if i != -1]
    if len(set(existing)) != len(existing):
        raise ValueError("不同类别不能复用同一原始通道")
    hp = job.hyperparams_dict()
    job.framework = FRAMEWORK
    job.set_hyperparams(dict(
        epochs=hp["epochs"], batch=hp["batch"], device=hp["device"], workers=0,
        patience=0 if data.get("patience") == 0 else hp["patience"],
        imgsz=base["width"], height=base["height"], classes=classes, channelMap=channels,
        optimizer="AdamW", lr0=0.0008, box_lr=0.00012, freeze="backbone+neck",
    ))
    meta.update(headProfile=dict(base, count=len(classes), names=classes), channelMap=channels)
