"""Editor metadata also drives server-side validation. No client code is executed."""

import math
import re

CATALOG = {}
MODELS = set()
REMOTE = set()


def number(label, value, low=0, high=1, step=0.01):
    return dict(label=label, default=value, min=low, max=high, step=step)


def option(label, value, *choices):
    return dict(label=label, default=value, choices=choices)


def text(label, value=""):
    return dict(label=label, default=value)


def switch(label, on=False):
    return dict(label=label, default=on)


def num(label, value=1, high=4096, low=0):
    return number(label, value, low, high, 1)


def seconds(label, value=3):
    return number(label, value, 0, 86400, 0.1)


def add(kind, name, description, *, extra=None, model=False, remote=False, **params):
    if model:
        MODELS.add(kind)
    if remote:
        REMOTE.add(kind)
        params["service"] = text("服务别名 · 由管理员配置")
    cat = {"输入": "source", "推理": "detect", "后处理": "logic", "输出": "sink"}[section]
    CATALOG[kind] = dict(
        label=name + "组件",
        description=description,
        category=cat,
        section=section,
        group=group,
        params=params,
        advanced=extra or {},
        model=model,
        remote=remote,
    )


section = "输入"
group = "视频任务"
add("source.rtsp", "视频输入", "接入已配置的视频流或视频文件")
group = "图片任务"
add("source.image", "图像输入", "上传 JPG 或 PNG，按单张图片执行流程")
section = "推理"
group = "通用组件"
preview = switch("是否预览此节点", True)
common = dict(conf=number("置信度阈值", 0.4), sampleFps=number("推理帧率", 15, 0.5, 15, 0.5), preview=preview)
add(
    "detect.yolo",
    "目标检测",
    "识别目标类别与位置，可按重叠图块检测小目标",
    model=True,
    extra=dict(
        nms=number("NMS 阈值", 0.45),
        autoCrop=switch("自动裁剪", True),
        tiled=switch("大图切分模式"),
        tileSize=option("切分尺寸", 640, 320, 512, 640, 960, 1280),
        overlap=number("切分重叠率", 0.1, 0, 0.5),
    ),
    **common,
)
for k, n, d in [
    ("classify", "图像分类", "使用分类权重识别整图或裁剪图类别"),
    ("pose", "关键点检测", "输出目标框与关键点坐标"),
    ("segment", "通用分割", "输出实例边界及轮廓"),
    ("general", "通用推理", "按 Ultralytics 权重任务输出预测"),
    ("defect", "缺陷检测", "使用缺陷检测或分割权重定位缺陷"),
    ("obb", "旋转目标检测", "识别旋转目标并保留四边形顶点"),
]:
    add("detect." + k, n, d, model=True, **common)
add("detect.ocr", "文字识别", "本地 OCR 识别文字行与坐标", conf=number("置信度阈值", 0.4))
for k, n, d in [
    ("face", "脸部识别", "匹配已登记的人脸或动物面部特征库"),
    ("action", "动作识别", "向动作模型传递连续帧"),
    ("density", "密度估计", "用专用模型估算区域密度与人数"),
]:
    add("detect." + k, n, d, remote=True, **({"frames": num("序列帧数", 8, 32, 2)} if k == "action" else {}))
for k, n, d in [
    ("diff", "图像差异检测", "提取与参考图的像素差异"),
    ("change", "变化检测", "提取与基准画面持续不同的区域"),
]:
    add(
        "detect." + k,
        n,
        d,
        delta=num("灰度差阈值", 32, 255),
        area=num("最低像素面积", 80, 10000000),
        **({"hits": num("持续帧数", 2, 120, 1)} if k == "change" else {}),
    )
section = "后处理"
group = "常用组件"
add(
    "logic.roi",
    "区域过滤",
    "按目标与多边形的重叠比例筛选目标",
    coverage=number("区域面积阈值", 0.5),
    show=switch("显示感兴趣区域", True),
    preview=switch("是否预览此节点"),
    extra=dict(measure=option("相交方式", "覆盖率", "覆盖率", "IoU")),
)
add(
    "track.bytetrack",
    "目标跟踪",
    "为连续目标分配跟踪编号并记录出现和消失",
    appear=switch("目标出现上报", True),
    disappear=switch("目标消失上报"),
    lost=seconds("跟踪丢失时间（秒）"),
    preview=preview,
    extra=dict(
        lastFrame=switch("上报最后出现画面", True),
        activation=number("跟踪阈值", 0.3),
        high=number("高分阈值", 0.4),
        iouThresh=number("匹配阈值", 0.6),
    ),
)
for k, n, d in [
    ("crop", "图像裁剪", "按目标位置截取子图"),
    ("resize", "图像缩放", "等比缩放原图或裁剪图"),
    ("temporal", "时序统计", "在滑动窗口内按命中帧数筛选"),
]:
    add("logic." + k, n, d)
add(
    "logic.control",
    "启用控制",
    "手动开关并按帧间隔触发后续节点",
    enabled=switch("启用", True),
    every=num("每 N 帧执行一次", 1, 10000, 1),
)
add("logic.enable", "条件使能", "上报类别达到指定数量时放行", labels=text("上报类别 · 逗号分隔"))
group = "条件过滤"
add(
    "logic.shape",
    "形状过滤",
    "限制目标宽高比和占原图面积的比例",
    minRatio=number("最小宽高比", 0, 0, 100),
    maxRatio=number("最大宽高比", 100, 0, 100),
    minArea=number("最小面积比", 0),
    maxArea=number("最大面积比", 1),
)
add("logic.confidence", "置信度过滤", "仅保留达到阈值的目标")
add("logic.classes", "类别过滤", "按编号或类别名称筛选")
pattern = text("正则表达式", "[0-9]+")
add("logic.regex", "文本格式过滤", "按正则匹配文字识别结果", pattern=pattern)
add(
    "logic.count_delta",
    "目标数量变化过滤",
    "比较相邻有效帧的目标数量",
    mode=option("变化方向", "任意", "任意", "增加", "减少"),
    minimum=num("最小变化量", 1, 10000, 1),
)
add(
    "logic.key_expr",
    "关键点表达式过滤",
    "使用 x0、y0、p0 等坐标和分数判断",
    expression=text("条件表达式", "y0 < y1"),
)
add(
    "logic.angle",
    "关键点角度过滤",
    "按三个关键点构成的夹角筛选",
    points=text("起点、顶点、终点编号", "11,13,15"),
    lower=num("最小角度", 0, 180),
    upper=num("最大角度", 90, 180),
)
direction = dict(tolerance=num("方向容差（度）", 45, 180))
add(
    "logic.facing",
    "目标朝向过滤",
    "比较关键点连线与绘制方向",
    points=text("起点、终点编号", "0,1"),
    **direction,
)
group = "计数计分"
add("logic.cross", "越界计数", "累计穿越有向线段的跟踪目标")
add("logic.count", "区域目标计数", "统计区域内符合条件的目标")
group = "数据处理"
pair = dict(subject=text("目标类别", "person"), reference=text("参照类别", "car"))
add("logic.overlap", "目标重叠", "按参照框对目标的覆盖比例筛选", **pair, threshold=number("最低覆盖率", 0.5))
add("logic.pass", "目标穿越", "跟踪目标进出参照区域，支持旋转框", **pair)
add(
    "logic.position",
    "目标位置",
    "筛选在参照框指定部位的目标",
    **pair,
    side=option("位置", "内部", "内部", "上半部", "下半部", "左半部", "右半部"),
)
add(
    "logic.expression",
    "表达式解释器",
    "根据框位置、尺寸、分数和数量执行条件表达式",
    expression=text("条件 · x,y,w,h,score,count", "score > 0.5"),
)
add(
    "logic.distance",
    "目标距离",
    "计算与最近参照目标的中心距离",
    **pair,
    maximum=num("最大距离（像素）", 300, 20000),
)
add("logic.dwell", "目标停留", "按持续出现时长筛选跟踪目标", seconds=seconds("最少停留秒数"))
add("logic.cross_time", "越界时间计算", "计算从进入到离开区域的耗时")
add(
    "logic.speed",
    "移动速度",
    "计算单位时间位移，比例尺为 1 时以像素计",
    scale=number("每像素对应距离", 1, 0.0001, 10000, 0.0001),
    minimum=number("最低速度", 0, 0, 100000),
)
add(
    "logic.undistort",
    "图像去畸变",
    "使用镜头径向和切向参数校正画面",
    focal=num("焦距（像素）", 900, 20000, 1),
    coeffs=text("k1,k2,p1,p2,k3", "-0.15,0,0,0,0"),
)
motion = dict(
    threshold=number("静止容差（像素）", 5, 0, 500, 0.5), motion=option("状态", "移动", "移动", "静止")
)
add("logic.stationary", "静止画面目标状态判断", "固定镜头下按相邻位置变化判断", **motion)
add("logic.direction", "移动方向", "按移动轨迹与指定方向的夹角筛选", **direction)
add("logic.render", "图像渲染", "将框、标签与关键点绘制到后续图像", thickness=num("线宽", 2, 10, 1))
add("logic.merge", "目标合并", "合并距离接近的同类框", gap=num("最大间距（像素）", 10, 2000))
add(
    "logic.sort_box",
    "目标框排序",
    "按框位置排序",
    sort=option("排序基准", "从左向右", "从左向右", "从右向左", "从上到下", "从下到上"),
)
add("logic.gray", "图像灰度化", "将绘制区域内的像素转为灰度")
add(
    "logic.match",
    "位置匹配",
    "按归一化坐标匹配预设位置名称",
    positions=text("名称,x,y · 每行一个", "A,0.5,0.5"),
    maximum=number("最大相对距离", 0.2),
)
add("logic.barcode", "条码识别", "读取图中的一维条码")
add("logic.external", "外部服务", "向管理员配置的服务发送目标信息，接收处理结果", remote=True)
add("logic.extra", "事件附加信息", "给下游结果附加键值", key=text("字段名", "site"), value=text("字段内容"))
add(
    "logic.python",
    "Python解释器",
    "受限 Python 表达式，禁止脚本、导入和系统调用",
    expression=text("输出到 value · x,y,w,h,score,count", "w * h"),
)
add("logic.qr", "二维码识别", "提取二维码文字和四角坐标")
add(
    "logic.sort",
    "目标排序",
    "按分数或面积排序并取前 N 个目标",
    sort=option("排序基准", "置信度", "置信度", "面积"),
    limit=num("数量", 5, 1000, 1),
)
add("logic.zone_enter", "进入区域", "同一目标中心从区域外到区域内时触发一次")
add("logic.zone_dwell", "区域停留", "在多边形内连续出现指定时间", seconds=seconds("最少停留秒数"))
add(
    "logic.extract",
    "文本内容提取",
    "提取首个匹配片段或指定捕获组",
    pattern=pattern,
    index=num("捕获组序号", 0, 32),
)
add("logic.region_crop", "区域裁剪", "裁剪多边形的外接矩形并遮蔽区域外像素")
add(
    "logic.zoom",
    "云台变焦",
    "按目标框向已接入的云台网关请求变焦",
    remote=True,
    interval=seconds("最短间隔（秒）", 10),
)
add(
    "logic.patrol",
    "云台巡航",
    "按顺序向已接入的云台网关请求预置位",
    remote=True,
    presets=text("预置位序列", "1,2,3"),
    interval=seconds("驻留时长（秒）", 30),
)
add(
    "logic.pixels",
    "区域像素差检测",
    "检测区域内的帧间变化",
    delta=num("像素差阈值", 25, 255),
    threshold=number("变化比例", 0.05),
)
add("logic.scale", "目标缩放", "以中心点等比放大或缩小检测框", scale=number("比例", 1.2, 0.01, 10))
add(
    "logic.timer",
    "定时开关",
    "在服务器本地时间段内放行，支持跨天",
    start=text("开始 HH:mm", "08:00"),
    end=text("结束 HH:mm", "18:00"),
)
add("logic.moving", "移动画面目标状态判断", "补偿镜头整体平移后判断目标运动", **motion)
add(
    "logic.cycle",
    "关键点序列提取",
    "按关键点从低到高再回落提取完整动作序列",
    point=num("关键点编号", 0, 256),
    amplitude=number("最小幅度（像素）", 30, 1, 2000),
)
add("logic.split", "目标拆分", "按行列将目标框拆分成网格", rows=num("行", 1, 8, 1), cols=num("列", 2, 8, 1))
add("logic.watch", "目标监控", "记录监控类别，触发类别出现时输出检查状态并重置", **pair)
add(
    "logic.select",
    "类别筛选",
    "按类别标签保留或剔除目标",
    labels=text("标签 · 逗号分隔", "person"),
    exclude=switch("反向筛选"),
)
add("logic.area", "目标面积比例", "对比两类目标的面积比例", **pair, minimum=number("最低面积比", 0.5, 0, 100))
add(
    "logic.continuity",
    "目标连续性判断",
    "采样细长目标，按缺口比例标记状态",
    labels=text("限定类别 · 留空自动找线"),
    threshold=number("最大缺口占比", 0.15),
)
add(
    "logic.panorama",
    "全景图透视投影",
    "将等距柱状全景图投影到指定视角",
    yaw=num("水平角", 0, 180, -180),
    pitch=num("俯仰角", 0, 90, -90),
    fov=num("水平视场角", 90, 170, 10),
    width=num("输出宽度", 960, 2048, 64),
)
group = "工业视觉"
add("logic.rotate", "图像旋转", "正角逆时针，负角顺时针。扩展画布并将下游检测结果映回原图。",
    angle=number("旋转角度（°）", 90, -180, 180, 0.1), preview=preview)
add("logic.belt", "皮带区域标定", "在原图沿输送方向依次标注成对带边。仅保存参照系，不裁剪画面。",
    preview=preview)
add("logic.orient", "输送方向归一化", "按标定首尾中心连线或指定方向旋转，检测结果自动回映。",
    direction=option("原图输送方向", "自动（按标定）", "自动（按标定）", "向右", "向左", "向上", "向下", "自定义"),
    bearing=number("自定义角度（从向右顺时针，°）", 0, -180, 180, 0.1),
    target=option("统一朝向", "向上", "向上", "向下", "向左", "向右"), preview=preview)
add("logic.relative_size", "目标相对尺寸判断", "以目标中心处标定横截面为基准，输出跨带比例。仅测量时保留全部目标。",
    percent=number("尺寸阈值（%）", 30, 0.1, 100, 0.1),
    policy=option("输出方式", "仅测量", "仅测量", "筛选"),
    sizeLabels=text("按比例判断的类别或编号", "超大煤块,煤块候选,big_coal"),
    exemptLabels=text("不受比例限制的类别或编号", "外来物,foreign object"),
    margin=number("临界复核范围（±百分点）", 0, 0, 20, 0.1), preview=preview)
add(
    "logic.nested_review", "嵌套检测框复核", "大框包含更高分的小框时标记大框。可分别连接全部、常规和待复核目标。",
    areaRatio=number("大框 / 小框最小面积倍数", 2, 1, 100, 0.1),
    containment=number("小框最小覆盖率", 0.8, 0.01, 1),
    scoreGap=number("小框最低分数优势", 0),
    sameClass=switch("仅比较同类目标", True), preview=preview,
)
add(
    "logic.confidence_bands", "分级置信度判断", "按分数分为高、中、低三档。缺少有效分数或上游标记的嵌套框优先进入复核。",
    high=number("高分下限（含）", 0.9),
    medium=number("中分下限（含）", 0.5),
    preview=preview,
)
group = "特定用途"
add("logic.license_side", "驾驶证正反面识别", "按 OCR 文字判断正面或副页")
add("logic.license_fields", "驾驶证字段解析", "从 OCR 文字中提取驾驶证字段")
section = "输出"
group = "通用组件"
add(
    "logic.result",
    "结果生成",
    "生成 JSON 结果，可附带目标截图",
    interval=seconds("上报间隔（秒）", 0),
    crops=switch("导出目标图像"),
    quality=num("导出图像质量", 85, 100, 1),
    full=switch("全量上报", True),
    extra=dict(trigger=switch("API 接口触发模式")),
)
add(
    "output.image",
    "图像生成",
    "将结果编码为 JPG 或 PNG",
    quality=option("图像质量", "中", "低", "中", "高", "PNG"),
    render=switch("渲染结果"),
    roi=switch("渲染感兴趣区域"),
)
add(
    "sink.video",
    "视频生成",
    "用 FFmpeg 编码并输出到配置的流地址",
    remote=True,
    codec=option("编码", "H264", "H264", "HEVC"),
    fps=num("帧率", 10, 30, 1),
)
group = "网络通信"
add("sink.http", "HTTP上报", "将 JSON 结果和可选图像上报给 HTTP 接收端", remote=True)
add("sink.zmq", "ZMQ上报", "通过 ZeroMQ PUSH 发送结果", remote=True)
add("sink.preview", "任务预览", "通过 ZeroMQ PUSH 发送 JPEG 预览帧", remote=True)


def config_for(kind, values):
    meta = CATALOG.get(kind, {})
    result = dict(values)
    if kind == "detect.yolo":
        result.setdefault("sampleFps", 4)
        result.setdefault("conf", 0.35)
    for key, spec in {**meta.get("params", {}), **meta.get("advanced", {})}.items():
        default = spec["default"]
        v = result.setdefault(key, default)
        if type(default) == bool:
            valid = type(v) == bool
        elif "choices" in spec:
            valid = v in spec["choices"]
        elif "min" in spec:
            valid = (
                type(v) in (int, float)
                and math.isfinite(v)
                and spec["min"] <= v <= spec["max"]
                and (spec["step"] != 1 or int(v) == v)
            )
        else:
            valid = isinstance(v, str) and len(v) <= 2048
        if valid and spec.get("step") == 1:
            result[key] = int(v)
        if not valid:
            raise ValueError(f"{meta['label']} · {spec['label']} 参数无效")
    if kind in REMOTE and result["service"] and not re.fullmatch("[a-zA-Z0-9_-]{1,48}", result["service"]):
        raise ValueError("请输入服务别名")
    return result
