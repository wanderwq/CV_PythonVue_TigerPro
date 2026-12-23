"""Versioned fact extraction for built-in scenes, followed by local decisions."""

from services.vl_catalog import BUILTINS

VERSION = "facts-v1"
HELMET, VEST, FIRE, FIGHT = (
    "VL_" + k + "_001" for k in ("HELMET", "VEST", "FIRE", "FIGHT")
)
UNKNOWN = "无法判断"

# Use compact counts for crowds: repeated identical tokens can exhaust the model's budget.
PPE = {
    HELMET: ("已戴安全帽", "未戴安全帽", "颜色不符", UNKNOWN),
    VEST: ("已穿反光衣", "未穿反光衣", "颜色不符", UNKNOWN),
}
SCHEMAS = {
    FIRE: {
        "火焰来源": ("独立明火", "火炬喷口", "水面反光", "焊接", UNKNOWN),
        "烟雾来源": ("独立烟雾", "火炬伴生烟", "雾或水蒸气", "焊接", UNKNOWN),
    },
    FIGHT: {
        "普通场景动作": ("击打", "推搡", UNKNOWN),
        "体育运动动作": ("击打", "推搡", UNKNOWN),
    },
}

GUIDE = {
    HELMET: "先看头顶是否有工业安全帽硬壳和帽沿。普通帽、裸头均为未戴安全帽。头部遮挡按参数跳过或填无法判断。",
    VEST: "只检查上身可辨认的人员。逐人看胸、腰、肩部反光带，衣领、袖口、亮色布料不能代替反光条。遮挡无法证实则填无法判断。",
    FIRE: "先看火焰根部是否只在工业火炬塔顶喷口。喷口火焰和伴生烟分别只记火炬喷口和火炬伴生烟，不重复记为独立火源。塔外另有火点或烟羽才另列。烟与雾不清填无法判断。",
    FIGHT: "先查拳套、围绳、裁判等比赛或训练证据。运动中的击打只列体育运动动作，场外另有独立冲突才列普通场景动作。拥抱、救助不计。动作性质不清填无法判断。",
}

LOCATORS = {
    "VL_ZONE_001": "输入已裁剪到检查区域，整张输入即区域。只核实当前占用，无需越界动作或画面内的边界线。按参数分别定位区内目标。",
    "VL_SHIP_001": "每艘船单独紧贴船体框选，不转写船名。",
    "VL_VESSEL_001": "从近到远逐艘定位，分别框出可辨认的大船和小艇，类型不清写未知。",
    "VL_WASTE_001": "按聚集带时同一水域连续漂浮物合为一个目标，混合材质在该目标的证据中分别描述，禁止因材质不同重复画框。排除岸边、桥面和干净水域。",
    "VL_CROWD_001": "达到阈值的人群逐组作为目标，框住该组人员整体最小范围。",
    "VL_OCR_001": "每行可读文字作为一个目标，label 填原文，框紧贴文字行。",
    "VL_CUSTOM_001": "按输出范围逐个列出匹配对象，同类目标分开编号、单独框选，不能用一个大框代替多个目标。",
    "VL_PHONE_001": "命中时 targets 的目标是手机本身，label 填手机，bbox 只给出手机四边的位置。人员和手部均不作为目标。未看到手机时不框。",
    "VL_DIGITAL_001": "读到数值时必须把每一个数字显示窗作为 targets 的条目。label 填数值和单位，bbox 只紧贴数字显示窗，不要框住整台设备。",
    HELMET: (
        "优先定位未戴帽者，label 写已戴安全帽、未戴安全帽、帽色不符或头部遮挡。"
        "已佩戴只框安全帽本体，四边贴合帽壳左右边缘、帽顶和帽沿下缘，排除脸、脖子、肩和躯干。"
        "未佩戴仅框头部，不框整个人。每位可定位者单独一框。密集时只列可辨认的个体，无法定位填 null。"
    ),
    VEST: "每位受检者在 targets 单独列出，框紧贴其上身，标注实际穿着状态。",
    FIRE: (
        "本项 targets 只列实际火焰与烟羽，严禁框选消防员、车辆、房屋或塔架。"
        "独立明火必须列为火焰，独立烟雾必须列为烟雾，工业火炬分别标为火炬喷口火焰、火炬伴生烟。"
        "火焰框从最高火舌至最低可见燃烧边缘，"
        "不含下方未燃烧的墙面、地面、人员、塔架和反光。烟框只含可分辨的烟羽主体，"
        "不框背景云层。分别测量，严禁复用火焰框。烟羽与火焰无法分离时保留烟的描述，烟的 bbox 填 null。"
    ),
}


def builtin(scene):
    original = BUILTINS.get(scene["code"])
    return (
        original
        and scene["prompt"] == original["prompt"]
        and scene["fields"] == original["fields"]
    )


def guidance(code):
    note = GUIDE[code]
    if code in PPE:
        return (
            note
            + "按检查对象逐人核对，每人只计入一类。忽略背景中仅有极小轮廓的路人。facts 按类别填写人数，必须是非负整数。不限颜色时颜色不符人数为 0。有遮挡而无法确认的单独统计。"
        )
    return (
        note
        + '仅提取事实，每个字段填数组，从以下选项逐项选值，确定没有则填 []，看不清填 ["无法判断"]。'
        + " ".join(
            key + " 可选 " + "/".join(values) for key, values in SCHEMAS[code].items()
        )
    )


def decide(scene, facts):
    code, params = scene["code"], scene["params"]
    if code in PPE:
        categories = PPE[code]
        if not isinstance(facts, dict) or facts.keys() != set(categories):
            return UNKNOWN, "人数缺失或无效，请复核"
        # The provider can quote JSON integers. Keep the original fields for review.
        counts = {}
        for key, value in facts.items():
            if (
                isinstance(value, str)
                and value.isascii()
                and value.isdecimal()
                and len(value) <= 9
            ):
                value = int(value)
            if type(value) is not int or value < 0:
                return UNKNOWN, "人数缺失或无效，请复核"
            counts[key] = value
        color = params["安全帽颜色" if code == HELMET else "反光衣颜色"]
        if counts["颜色不符"] and color == "不限颜色":
            return UNKNOWN, "颜色与检查参数矛盾，请复核"
        violations = counts[categories[1]] + counts["颜色不符"]
        unknown = counts[UNKNOWN]
        limit = int(params["最少违规人数"])
        status = "未命中"
        if violations >= limit:
            status = "命中"
        elif unknown and (
            sum(counts.values()) == unknown or violations + unknown >= limit
        ):
            status = UNKNOWN
        return status, f"违规 {violations} 人，待核实 {unknown} 人，阈值 {limit} 人"

    schema = SCHEMAS[code]
    if (
        not isinstance(facts, dict)
        or facts.keys() != schema.keys()
        or any(
            not isinstance(facts[key], list)
            or any(v not in choices for v in facts[key])
            for key, choices in schema.items()
        )
    ):
        return UNKNOWN, "事实字段缺失或无效，请复核"
    if code == FIRE:
        sources = set()
        if params["检查类型"] != "仅烟雾":
            sources.update(facts["火焰来源"])
        if params["检查类型"] != "仅明火":
            sources.update(facts["烟雾来源"])
        alarms = {"独立明火", "独立烟雾"}
        if params["工业火炬"] == "一并报告":
            alarms.update(("火炬喷口", "火炬伴生烟"))
        if params["海雾和水蒸气"] == "不排除":
            alarms.add("雾或水蒸气")
        if params["水面反光"] == "一并报告":
            alarms.add("水面反光")
        if sources & alarms:
            return "命中", "报告" + "、".join(sorted(sources & alarms))
        if UNKNOWN in sources:
            return UNKNOWN, "来源不清，请复核"
        return "未命中", "单列干扰项 " + "、".join(
            sorted(sources)
        ) if sources else "未发现指定烟火"

    actions = {"击打"} if params["动作"] == "仅击打" else {"推搡", "击打"}
    ordinary, sports = set(facts["普通场景动作"]), set(facts["体育运动动作"])
    if ordinary & actions:
        return "命中", "疑似非运动冲突"
    if sports & actions:
        if params["运动场景"] == "一并报告":
            return "命中", "运动场景按配置报告"
        return UNKNOWN, "体育运动单列复核，不直接告警"
    if UNKNOWN in ordinary | sports:
        return UNKNOWN, "动作不清，请复核"
    return "未命中", "未见指定冲突动作"
