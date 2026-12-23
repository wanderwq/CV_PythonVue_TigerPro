"""Verified BM1684 1.0.71 detection graphs. Never identify a graph by its editable source label."""
from typing import NamedTuple

# SHA-256 of the original adapted ONNX -> (model key, width, height, class channels)
GRAPHS = {
    "96f8202ac369e8f887c1e685cbc10d669515102066a14794f68f1e76c3b9b5ef": ("bm-metro-black-screen", 832, 480, 2),
    "76e02892df5c4a1de7db6136bf476dcbbb724a0b41a240782a090c4f92d29590": ("bm-traffic-falling", 960, 544, 1),
    "211adcff3b80b28b9e3ff889d0aa5a6a832bcc9335b9bc1549c0a0a0d79054b7": ("bm-student-behavior", 768, 448, 6),
    "57dc8e52565fc625c5603c89ff1f3ebb5bbf6f3a8897931259800d9590bb737c": ("bm-cover-broken", 1280, 768, 1),
    "d89630d0227d72c0814e3d218be42da3d37f97654a59b5b433006b9f947f0943": ("bm-minor-multi-rope", 320, 320, 4),
    "45c93eb7596fd1574d8a5ac7d3ec3c8889f6bdcc4d1abb3eaa50a0bb5b712321": ("bm-miner-lamp", 256, 256, 4),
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
    # SE5 4X, phase 1. Only the original adapted graphs are training bases.
    "58888705f855fc8e2fcaecb8d24be468df17b84eec7b46b5352513ce747b9215": ("bm-boat", 832, 480, 4),
    "6825e5a8163f5fe345ee82a0137bd780405949e212c31d82b18007ce66c8a7fe": ("bm-boat-hatch", 640, 384, 2),
    "84397a21a7a067e4e712c354b839456ac459e94680028014f3d9765854e5b282": ("bm-boat-life-jacket", 256, 256, 6),
    "79eec22bc63ad5b7bba90fcb1e202e27a678df7406961e15b10802f6fb0e2f4e": ("bm-boat-safety-net", 832, 480, 2),
    "a6978a3e1c1f3b7378e8deba6c5725ee14bb159e1a57c475f6c832d836181116": ("bm-fire-big", 768, 448, 2),
    "d75007d6b0e0f03861bbd41fce3ee8ef1e87f21345052a163562b312fe0497a3": ("bm-fishing", 832, 576, 3),
    "2987eea0df0047f3823c1d278f60cce91ded2bb019e5c400e6c90aca31284d15": ("bm-hotwork", 832, 480, 3),
    "ee4d2e8243ce9bbd0cd377ba42f8a460f5bd13ae07374a4cf8406892eda82557": ("bm-minor-protective", 256, 256, 14),
    "7179a0157cbcdeebb0b9181d18997dbf9a3fb5778b14dd0a8d3322c1588e68ef": ("bm-swimming", 960, 544, 2),
    "346d5cfca1d0f83c1ed70bee0a5367503a135fb36f2907426bb9a030a45374a7": ("bm-uav-people-vehicle", 1280, 768, 8),
    # SE5 complete package, verified originals for detector-head fine-tuning.
    "804d1717924364f104c0dbefdb5c240dfa52cc474301efa42d8bd889c5bf1769": ("bm-bike-helmet", 768, 448, 9),
    "af997e8da969a7a1be5f1167b90dd0e9cae4ba3ee6924b8d589782f4a8ddcb14": ("bm-bird", 960, 544, 2),
    "7af26ed6f7d70302b5585c584ae635fdf797cb9caa8ca79c48a1d091260fe6f9": ("bm-boat-bridge", 640, 384, 3),
    "beda55c03ec744780ba1f5773389c14a3cc15abc461f1e54c2f25a12ef5b8302": ("bm-body-det", 640, 384, 2),
    "7ab450e6ce6c5e54b59c2d58d77fcb5843ac0cf55fd1a0a0e947324a981bc5d7": ("bm-charging-cable", 832, 480, 3),
    "9edb13d4bcda4f246adaeb7f762e6bfb2f608eb27f623caf392228211c06d31a": ("bm-climb-ladder", 640, 384, 4),
    "efd2a98b2e93671e17b829d8bbf92519a6d788373fc88f1ad1c8f6a1aecef6de": ("bm-config-uav", 1280, 768, 25),
    "c09a579f547df3203da98bd3d8d7efe64a6af537321bb01a10bac2b586f23d4a": ("bm-construction-truck", 768, 448, 13),
    "acb659386330b5fd784199349b69daf907dd86035477d784dae9c0c24fe80953": ("bm-container-reg", 832, 832, 36),
    "2dceea1a6dacd6909e52d42401700b5a47a3e20e5855cbf94123da04bb26f261": ("bm-driver-behavior", 512, 288, 9),
    "3fce90801a8fda9fb6ef7c78acdd2c2fbf6621b7559dae5ad57fd32f9485b538": ("bm-ele-xt", 832, 576, 2),
    "02975518dcdd090fc6b0516e47681e6ad66be9cdc9fbf6e15c4776caba001629": ("bm-ele-xun", 832, 576, 11),
    "cffe7af1b265647b26d598ad801e6242651b620ab03cdcb5f78d3d51918ef90c": ("bm-electric-nest", 832, 480, 2),
    "bb4377fa30015274da13459c5e8144d5e6a8886b9eb772e4d6069a14bb1fcdd8": ("bm-forklift", 640, 384, 3),
    "4a86da2d2aa42e9b8215bbbf15ed0c8c8b53433746c6acfca81f6202b003762a": ("bm-garbage", 960, 544, 7),
    "dfbb5fdd70976b16349d983db3768acee25481277fdf6f4dbddeb72552364bfc": ("bm-hand", 512, 320, 1),
    "8f50559890f8509d423dd3db76797132b0cbd60da9892270a62110a3d7d45934": ("bm-highway-markings", 832, 576, 2),
    "e2446d70f0b2c03c043199018b2348ef758f281bd3e8e1a002bf1bdd95a1c0e4": ("bm-highway-signs-det", 832, 576, 1),
    "efa50880e9d3fb11f8c8680ed9e2539bd3dbce45825dfea3b456f51786fcca96": ("bm-hook", 768, 448, 4),
    "70bef9f9a460a8569495d3fad0b81834790e81ed59ee8fa47e2de3f36c38aa6b": ("bm-indicate-light", 1280, 768, 2),
    "8b97999369f67ba4be1767caac3dc11889d31682517cb66b2d964e4be9cd5444": ("bm-isolator-joint", 832, 576, 1),
    "4cc4d527cd88c8a57dfba76190224c09d04a2d7c8643a0f38f8fb72c4a8eaf32": ("bm-jyz", 832, 576, 2),
    "722f55316d3c3bc8a5c3025ddde3806abb94d6456a09a689a15c1984bc88645c": ("bm-land-slide", 832, 544, 5),
    "5b75b3cac6882e63bb40abad9df380dab6c21b746be5f793dc75e6fcd02af618": ("bm-lane-crack", 832, 576, 4),
    "e4c8e40bad292993623845d770e80e9f9a2da74d652cc629065b6c6587289f31": ("bm-machine", 960, 544, 12),
    "028d248e30c9781d1ae838d6018f4f30a3fa99cdb8e735d8834ec9cdffd6c2b0": ("bm-manhole-cover", 768, 448, 2),
    "8f5593b632a0e4420d0ed2855ecf79fed7e7119a5fba6489d9ff9063edfb109f": ("bm-meter", 832, 576, 3),
    "edd85d9c048a4f731c4bdb1ba6807e59bc13ada2ef97303b19fd940d3512b304": ("bm-metro-door", 640, 384, 2),
    "fd7e1cb6e0058d99027993434f95b37cd5519e25f372d54a75dafe2cd2ea0b3e": ("bm-metro-glass", 832, 480, 1),
    "1ab1010afa9f34ae471637ba175e80e1f6e8b4b564439b35afc75a94a78935de": ("bm-minor-hat", 256, 256, 12),
    "08df1e0ad7c98d8c998a58383679725182cb0b2386c717934388f0a0ca541a99": ("bm-people-big", 832, 480, 5),
    "c5ce3e5fa45afa281df7766990f50001aebc3fb93f8da33fa3c1dea39753e024": ("bm-piple-pollution", 640, 384, 2),
    "8381d24c627964c5e9efcbf928e19544994df8828e76ae9395ec9163066fe7c1": ("bm-poultry", 768, 448, 3),
    "a3d71eb49dfb887ef7204ca60c015566072d6edd43e56a1fc286b14e5c69393b": ("bm-recycle-bin", 832, 576, 4),
    "950c92927bb5c9eafdba70d3a43185dec3873e59a4aeb71794e6b3f98ce9ce21": ("bm-river-garbage", 832, 480, 1),
    "64781722c023ddb99b6652fe0445d3c10767b83d76285ba76438251695a42a15": ("bm-traffic-cones", 960, 544, 5),
    "41f3f3500b04c03f6710bd6bb2c04b00ac4dad41d06728b1b9aa44828f4847de": ("bm-uav-people", 1280, 768, 1),
    "9f61d6d5c1dffaa4cddb4c7b74ada924ff2d2317b0722fa1422a656f6f8520ee": ("bm-uav-vehicle", 960, 544, 1),
    "c247e48aec6ceaa230d8e74ab6728739c9650bfb8300b686cc66a4928ce69933": ("bm-vehicle-tiny", 640, 384, 11),
    "1cdcf0041b3f284f137b760aab3cd0ff40f10ade77cb5fc266ab298e5adbaa76": ("bm-warehouse-door", 832, 480, 2),
    "a07b9103c07994686135082da5f5f5ec7c468300d1d4126974dd3ee05c2bb2af": ("bm-warning-signal", 960, 544, 2),
    "53587d097525a1819676bbb2786e7ee4dde5882ccb329cd0b4c77446c86a75f9": ("bm-xfqc", 832, 480, 2),
    # SE5 1.0.71 scene-verified heads. Channel order is fixed by the original decoder.
    "58790f2596ff1e7b0476f4f88085a4ec1e76ead83ea268a99ea6d654c7d3a40e": ("bm-banners", 832, 480, 1),
    "36cc08247075c784075e2ad5031a65171aedcea19fcee7188243b2c591fa7e3b": ("bm-building-defect", 960, 544, 2),
    "12543a67644b7983be6f9d32b60563e967d04c09ac6dcff79d71b9edb99fe7ba": ("bm-construction-waste", 960, 544, 2),
    "ff4e62b1bdf925eabc0097f122a5b3f403b0315e347f3a58f6e665885e04e16e": ("bm-conveyor-move", 832, 480, 1),
    "df13c94c194997167da48ea94ea5ffccb27336630ccad4e27aaf14d8ba8e3dd1": ("bm-corridor-heap", 832, 480, 2),
    "71a844fe2ed8a0e936d49207c0891dba8b9adf833621d4b5b9e5a32fd56b79eb": ("bm-ebike", 768, 480, 4),
    "88cc623e7fc410221420da09ad4da485b33248e522ddf63ed57fc8cb530869d0": ("bm-ele-hxq", 768, 448, 2),
    "9e72315365b9d9a406cf1154acdccc8b82d0211172299c07636072b23cd88a4e": ("bm-flammable", 832, 480, 2),
    "83f49a57c8bbf6b0bf9132322bc623a957f28917ed1e2161eb1fbc2ae28ac121": ("bm-minor-jyz", 832, 832, 1),
    "00b6d9ded192c4c5f9dd9a4675b381f8503d9642a1f53e751053357e672732e7": ("bm-stall", 960, 544, 2),
    "b55cf5a16664863d06e3ebc54f10ab2eef91120a847af4066a2e39fa71143cb8": ("bm-waterdrop", 960, 544, 1),
}

FRAMEWORK = "kyeeai-head"


class Scene(NamedTuple):
    labels: tuple[str, ...]
    # Conservative platform alert floors. None keeps a channel out of alarms.
    floors: tuple[float | None, ...]
    duration: int = 0
    interval: int | None = None


# Original SE5 1.0.71 decoder order. A trained head may reorder these labels.
# Video duration and interval are in seconds. Do not infer a fault from context.
SCENES = {
    # Local trial policies. Never infer absence of PPE from a missing detection.
    "bm-metro-black-screen": Scene(("亮屏", "黑屏候选"), (None, .55), 3, 30),
    "bm-traffic-falling": Scene(("路面遗留物候选",), (.45,), 10, 60),
    "bm-student-behavior": Scene(("讨论", "举手", "站立", "教师讲话", "低头", "书写"),
                                 (None, .50, None, None, None, None), 1, 1),
    "bm-cover-broken": Scene(("盖板破损候选",), (.60,), 2, 30),
    "bm-minor-multi-rope": Scene(("安全绳", "绳扣", "安全带", "腰扣"), (None,) * 4),
    "bm-miner-lamp": Scene(("矿灯", "头部正面", "头部背面", "未佩戴候选"), (None,) * 4),
    "bm-stall": Scene(("摊位", "遮阳伞"), (.50, .50)),
    "bm-banners": Scene(("横幅",), (.50,), interval=10),
    "bm-construction-waste": Scene(("堆物", "建筑垃圾"), (.50, .50), interval=60),
    "bm-building-defect": Scene(("露筋", "墙面剥落"), (.50, .50), interval=10),
    "bm-ebike": Scene(("电动车", "头部", "自行车", "其他"), (.50, None, None, None), 3, 30),
    "bm-minor-jyz": Scene(("绝缘子破损",), (.50,)),
    "bm-ele-hxq": Scene(("呼吸器正常", "呼吸器异常"), (None, .50), interval=60),
    "bm-corridor-heap": Scene(("楼道堆物", "未启用通道"), (.60, None)),
    "bm-conveyor-move": Scene(("输送带托辊",), (None,)),
    "bm-flammable": Scene(("动火作业", "可燃物"), (.50, .50), 3, 0),
    "bm-waterdrop": Scene(("水滴",), (.50,)),
}


def profile(details):
    graph = GRAPHS.get(details.get("sha256"))
    if graph:
        key, width, height, count = graph
        scene = SCENES.get(key)
        return dict(key=key, width=width, height=height, count=count,
                    names=list(scene.labels) if scene else [])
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
