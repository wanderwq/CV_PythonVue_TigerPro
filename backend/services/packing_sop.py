"""Versioned, declarative packing process. No user code or camera coordinates."""
from services import sop_runtime
CUSTOM = "se7-sop-v2"
RUNTIME = "se7-sop-v1"
ROLES = {
    "open": ("open_box", "开箱"), "closed": ("closed_box", "合盖"),
    "main": ("main", "主件"), "kit": ("kit", "配件包"),
    "manual": ("manual", "说明书"), "label": ("label", "标签"),
    "empty": ("empty", "空槽")
}


def usable(value):
    return (isinstance(value, str) and 1 <= len(value) <= 128 and value.strip() == value
            and value.isprintable())


def initial(classes):
    available = {v for v in classes if usable(v)}
    if len(available) < len(ROLES) or len(available) != len(classes):
        raise ValueError("包装齐套需要至少 7 个不同的模型类别，含开箱、合盖、主件、配件包、说明书、标签和空槽")
    # Never silently assign unrelated classes. Unknowns remain blank until explicitly mapped.
    labels = {key: next((v for v in names if v in available), "") for key, names in ROLES.items()}
    return dict(schema=1, kind="packing", labels=labels, order="either", optionalManual=False,
                minFps=5, stableMs=400, stepSeconds=15, cycleSeconds=60)


def validate(spec, fields, *, draft=False, classes=None):
    if isinstance(spec,dict) and spec.get("schema")==2:
        if draft and isinstance(spec.get('labels'),dict):
            spec=dict(spec,labels={k:(v if v!='' else 'unassigned/'+k) for k,v in spec['labels'].items()})
        sop_runtime.validate(spec)
        return check_fields(fields)
    keys = {"schema", "kind", "order", "optionalManual", "minFps", "stableMs", "stepSeconds",
            "cycleSeconds", "labels"}
    if (not isinstance(spec, dict) or set(spec) != keys or type(spec["schema"]) is not int
            or spec["schema"] != 1 or spec["kind"] != "packing"
            or spec["order"] not in ("either", "kit-first", "manual-first")
            or type(spec["optionalManual"]) is not bool):
        raise ValueError("请核对包装齐套规则的版本、步骤顺序和必选项")
    if type(spec["minFps"]) is not int or spec["minFps"] not in (1, 2, 5):
        raise ValueError("最低采样频率只能为 1、2 或 5 帧/秒")
    for key, title, low, high in (
        ("stableMs", "稳定时长（毫秒）", 200, 3000),
        ("stepSeconds", "单步时限（秒）", 1, 3600),
        ("cycleSeconds", "整轮时限（秒）", 1, 86400),
    ):
        if type(spec[key]) is not int or not low <= spec[key] <= high:
            raise ValueError(f"{title}须为 {low} 至 {high} 的整数")
    labels = spec["labels"]
    if not isinstance(labels, dict) or set(labels) != set(ROLES):
        raise ValueError("请完整指定包装齐套的 7 类检测结果")
    seen = set()
    for key, (_, title) in ROLES.items():
        value = labels[key]
        if draft and value == "":
            continue
        if not usable(value):
            raise ValueError(f"请为“{title}”选择有效的模型类别")
        if value in seen:
            raise ValueError(f"“{title}”不能重复使用已绑定的类别")
        if classes is not None and classes.count(value) != 1:
            raise ValueError(f"“{title}”对应的类别在当前模型中不存在或有重名，请重新选择")
        seen.add(value)
    check_fields(fields)


def check_fields(fields):
    if (fields["Region"] != dict(Default="full", Editable=False, Options=["full"])
            or fields["Interval"] != dict(Default=0, Editable=False, Min=0, Max=0)
            or "Advanced" in fields):
        raise ValueError("包装齐套须在盒端标定各槽位，不能启用通用区域、告警间隔或高级过滤")


def verify_graph(spec, fields, nodes, dependencies):
    detectors = [n for n in nodes if n["type"] == "detect.yolo"]
    custom=isinstance(spec,dict) and spec.get("schema")==2
    if (len(detectors)!=len(dependencies) or not 1<=len(detectors)<=(4 if custom else 1) or
            sum(n["type"] == "source.rtsp" for n in nodes) != 1):
        if custom:
            raise ValueError("自定义包装须一路输入、1 至 4 个不同模型的检测节点")
        raise ValueError("包装齐套需要一路输入和一个 YOLO11 检测节点")
    if any(n["type"] == "logic.classes" or n["type"] == "logic.alert" and
           (n["config"].get("classes") or n["config"].get("region")) for n in nodes):
        raise ValueError("包装齐套不能在编排中提前过滤类别或区域，请在盒端标定")
    if custom:
        validate(spec,fields)
        sop_runtime.check_sources(spec,list(dependencies.values()))
        if any(n['config'].get('sampleFps',5)<spec['minFps'] for n in detectors):
            raise ValueError("每个模型的采样频率均须达到包装工序下限")
        from services.sop_replay import preflight
        preflight(spec)
        return
    model = dependencies[detectors[0]["config"]["releaseId"]]
    validate(spec, fields, classes=model["labels"])
    fps = detectors[0]["config"].get("sampleFps", 5)
    if type(fps) not in (int, float) or not fps >= spec["minFps"]:
        raise ValueError("检测节点采样频率低于包装工序的最低要求")
