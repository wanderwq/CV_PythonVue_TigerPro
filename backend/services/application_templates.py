"""Creation presets. Only server-defined nodes enter the initial (unpublished) draft."""

from copy import deepcopy

GPU = "NVIDIA GPU"
CHIPS = [GPU, "AI智能盒子", "BM1684", "BM1684X", "IVP03A", "算能SE5盒子"]
CATEGORIES = [
    "通用类型",
    "面积/体积",
    "方向判断",
    "距离告警",
    "逻辑处理",
    "数量计算",
    "脸部识别",
    "车牌识别",
    "关键点",
    "行驶证识别",
]
VIDEO, IMAGE = "视频流服务", "图片服务"
FULL = [[0, 0], [1, 0], [1, 1], [0, 1]]
COUNT = ("logic.count", {"region": FULL})
TRACK = "track.bytetrack"
DETECT = "detect.yolo"
OCR = "detect.ocr"
ROI = "logic.roi"
# One recipe can serve two different input types. Keys remain stable across renames.
RECIPES = {}


def preset(key, name, category, tags, example, description, *steps):
    RECIPES[key] = {
        "name": name,
        "category": category,
        "tags": tags.split(),
        "example": example,
        "description": description,
        "steps": steps,
    }


preset(
    "detect",
    "目标检测与识别",
    "通用类型",
    "行人检测 口罩识别 垃圾检测",
    "coco-v8s",
    "检测画面中的目标，标出位置、类别与置信度。",
    DETECT,
    ROI,
)
preset(
    "classify",
    "物体分类",
    "通用类型",
    "电池分类 垃圾分类 水果分类",
    "mobilenet-v2",
    "识别整张画面的类别，也可在编排中加入目标裁剪。",
    "detect.classify",
)
preset(
    "pose",
    "姿态识别",
    "通用类型",
    "人体姿态检测",
    "yolo11n-pose",
    "定位人体关键点，在画面中绘制姿态骨架。",
    "detect.pose",
)
preset(
    "area",
    "面积计算",
    "面积/体积",
    "路面积水面积计算 湖面积水面积计算",
    "rf-detr-seg-medium",
    "分割目标轮廓，比较目标与参照物的面积比例。",
    "detect.segment",
    "logic.area",
)
preset(
    "volume",
    "体积计算",
    "面积/体积",
    "垃圾体积计算 水体积计算",
    "mobile-sam",
    "提取轮廓并裁剪目标。体积换算需标定并配置计算服务。",
    "detect.segment",
    "logic.external",
)
preset(
    "direction",
    "方向判断",
    "方向判断",
    "行人逆行检测 车辆逆行检测",
    "coco-v5s",
    "连续跟踪目标，筛选沿指定方向移动的目标。",
    DETECT,
    TRACK,
    ("logic.direction", {"line": [[0.2, 0.5], [0.8, 0.5]]}),
)
preset(
    "count",
    "目标数量统计",
    "数量计算",
    "车站人流统计 公园人流统计",
    "bm-head",
    "在指定区域内统计当前画面中的目标数量。",
    DETECT,
    COUNT,
)
preset(
    "distance",
    "距离告警",
    "距离告警",
    "工地安全距离告警",
    "ppe-detection",
    "筛选与参照物距离小于阈值的目标，距离单位为像素。",
    DETECT,
    "logic.distance",
)
preset(
    "absence",
    "离岗检测",
    "逻辑处理",
    "监控室离岗检测 办公室离岗检测",
    "bm-people",
    "统计岗位区域人数，持续空岗判定需设置时间规则。",
    DETECT,
    ROI,
    COUNT,
    "logic.count_delta",
)
preset(
    "small",
    "小目标检测",
    "通用类型",
    "抽烟检测 打电话检测",
    "yolo26-smoking-detection",
    "将大图切成重叠图块检测，合并小目标识别结果。",
    (DETECT, {"tiled": True}),
)
preset(
    "action",
    "动作识别",
    "通用类型",
    "运动动作识别 安检工作人员动作识别",
    "bm-behavior",
    "分析连续视频帧，需配置动作识别服务。",
    "detect.action",
)
preset(
    "cycle",
    "动作计数",
    "通用类型",
    "跳绳计数",
    "rtmpose-m",
    "按跟踪目标的关键点位移提取完整动作周期。",
    "detect.pose",
    TRACK,
    "logic.cycle",
)
preset(
    "ocr",
    "文字识别",
    "通用类型",
    "字母识别 广告牌文字识别",
    "PP-OCRv6_medium_rec_onnx",
    "识别整幅画面中的文字，输出文本和位置。",
    OCR,
)
preset(
    "face",
    "脸部识别",
    "脸部识别",
    "人脸识别 牛脸识别",
    "opencv-yunet-sface",
    "与已登记的特征库进行比对，需配置脸部识别服务。",
    "detect.face",
)
preset(
    "plate",
    "车牌识别",
    "车牌识别",
    "车牌识别",
    "sec-plate-yolov8",
    "检测车牌并逐个裁剪，识别车牌文字。",
    DETECT,
    "logic.crop",
    OCR,
)
preset(
    "crowd",
    "区域聚集",
    "数量计算",
    "人员聚集",
    "bm-head",
    "统计区域人数，达到设定人数后输出目标。",
    DETECT,
    COUNT,
    ("logic.enable", {"minimum": 3}),
)
preset(
    "corridor",
    "楼道杂物识别",
    "通用类型",
    "楼道杂物识别",
    "detr-resnet-50",
    "筛选通道内持续静止的物品，需绑定相应检测模型。",
    DETECT,
    ROI,
    TRACK,
    "logic.stationary",
)
preset(
    "encoded",
    "目标检测与识别(视频编码)",
    "通用类型",
    "行人检测 口罩识别 垃圾检测",
    "yolo26s",
    "绘制检测结果并编码输出视频，需配置视频输出。",
    DETECT,
    "logic.render",
)
preset(
    "parallel",
    "一阶段并行",
    "通用类型",
    "",
    "yolo26n",
    "同一帧分发给两个检测模型，并行推理后合并结果。",
    DETECT,
)
preset(
    "state",
    "目标状态检测",
    "通用类型",
    "",
    "bm-behavior-v2",
    "检测指定类别的状态，在触发条件满足时输出检查结果。",
    DETECT,
    "logic.watch",
)
preset(
    "crop-ocr",
    "文字识别",
    "通用类型",
    "字母识别 广告牌文字识别",
    "PP-OCRv6_medium_det_onnx",
    "先检测文字所在的目标区域，再裁剪并逐个识别。",
    DETECT,
    "logic.crop",
    OCR,
)
preset(
    "dial",
    "表盘读数",
    "关键点",
    "表盘读数",
    None,
    "定位表盘关键点，实际读数需配置专用模型和刻度换算服务。",
    "detect.pose",
    "logic.external",
)
preset(
    "license",
    "行驶证识别",
    "行驶证识别",
    "行驶证识别",
    None,
    "提取证件文字行，按位置排序。字段解析需配置行驶证规则。",
    OCR,
    "logic.sort_box",
)

TEMPLATES = {
    f"{prefix}-{key}": (key, mode)
    for prefix, mode, keys in [
        (
            "video",
            VIDEO,
            "detect classify pose area volume direction count distance absence small action cycle ocr face plate crowd corridor encoded parallel state",
        ),
        ("image", IMAGE, "detect classify pose area volume crowd small ocr"),
        ("video", VIDEO, "crop-ocr"),
        ("image", IMAGE, "dial license face"),
    ]
    for key in keys.split()
}


def catalog(examples):
    for tid, (key, mode) in TEMPLATES.items():
        item = RECIPES[key]
        yield {
            "id": tid,
            "service": mode,
            "name": item["name"],
            "category": item["category"],
            "tags": item["tags"],
            "description": item["description"],
            "previewId": examples.get(item["example"]),
        }


def build_draft(tid, name, project_id):
    if not isinstance(tid, str) or tid not in TEMPLATES:
        raise ValueError("请选择有效模板")
    key, mode = TEMPLATES[tid]
    nodes, edges = [], []

    def add(step, level, *parents, y=210):
        kind, config = step if isinstance(step, tuple) else (step, {})
        nid = f"n{len(nodes) + 1}"
        nodes.append(
            {"id": nid, "type": kind, "config": deepcopy(config), "position": {"x": level * 320, "y": y}}
        )
        edges.extend([p, nid] for p in parents)
        return nid

    source = "source.image" if mode == IMAGE else ("source.rtsp", {"cameraId": 1})
    tail = add(source, 0)
    if key == "parallel":
        left, right = (add(DETECT, 1, tail, y=y) for y in (100, 320))
        tail = add(("logic.join", {"mode": "or", "scope": "frame"}), 2, left, right)
        level = 2
    else:
        for level, step in enumerate(RECIPES[key]["steps"], 1):
            tail = add(step, level, tail)
    if mode == VIDEO and key == "detect":
        level += 1
        tail = add(TRACK, level, tail)
    result = add(("logic.result", {"crops": key == "volume"}), level + 1, tail)
    image = add(("output.image", {"render": True}), level + 2, result)
    if key == "encoded":
        add("sink.video", level + 3, image)
    return {"name": name, "projectId": project_id, "nodes": nodes, "edges": edges}


def deployment_issue(version, dag):
    info = version.pipeline.application
    if version.version < 1:
        return "应用待配置，请先保存编排版本"
    if info and info.chip != GPU:
        return f"{info.chip} 设备尚未接入，仅支持配置，不能启动或部署"
    if any(n["type"] == "source.image" for n in dag.get("nodes", [])):
        return "图片服务请使用单图调试"
    return ""


def check_target(version, dag):
    issue = deployment_issue(version, dag)
    if issue:
        raise ValueError(issue)


def decode_cover(value):
    """Normalize a client thumbnail; strip metadata and bound the MySQL BLOB size."""
    import base64
    from io import BytesIO

    from PIL import Image, ImageOps

    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 1500000 or not value.startswith("data:image/jpeg;base64,"):
        raise ValueError("请重新上传有效的封面图片")
    try:
        raw = base64.b64decode(value.split(",", 1)[1], validate=True)
        with Image.open(BytesIO(raw), formats=["JPEG"]) as src:
            if max(src.size) > 1280:
                raise ValueError
            image = ImageOps.fit(src.convert("RGB"), (480, 270))
            image.info.clear()
            for quality in (84, 65, 40):
                out = BytesIO()
                image.save(out, "JPEG", quality=quality)
                if out.tell() <= 65535:
                    return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("封面图片无效") from exc
    raise ValueError("封面图片过大")
