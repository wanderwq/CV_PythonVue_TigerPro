"""Intent extraction is advisory. Only validated fields enter the local, output-only recipe."""

import itertools
import re


def _extract(text):
    from deepseek import Config, chat_json

    if not Config.DEEPSEEK_API_KEY:
        return None
    return chat_json(PROMPT, text, timeout=10)


RULES = {"appear": "出现", "enter": "进区", "dwell": "区域停留"}
SHIPS = ("散货船", "集装箱船", "渔船", "普通货船", "矿石船", "客船")
LABELS = {
    **{k: k for k in SHIPS},
    "人": "person",
    "行人": "person",
    "人员": "person",
    "汽车": "car",
    "轿车": "car",
    "卡车": "truck",
    "自行车": "bicycle",
    "船": "boat",
    "船舶": "boat",
}
PROMPT = """只提取用户明说的单一视觉条件，输出 JSON，缺失为 null。
rule 为 appear(全画面出现)、enter(从外进入)、dwell(区内连续出现)、unsupported(组合、排除、方向、静止等)。
target 为原文目标词，不要猜测。seconds 为明确的停留秒数。不得生成代码、节点、设备或模型 ID。"""


def parse(text, cloud=False):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise ValueError("请用 1 到 500 字描述一个识别条件")
    raw, source = {}, "本地规则"
    if cloud:
        try:
            data = _extract(text)
            if isinstance(data, dict):
                raw, source = data, "DeepSeek"
        except Exception:  # noqa: BLE001 - any provider failure falls back to local parsing
            source = "云端暂不可用，已用本地规则"
    words = re.findall("|".join(sorted(LABELS, key=len, reverse=True)), text)
    target = raw.get("target")
    if isinstance(target, str) and target in text and 0 < len(target) <= 32 and not words:
        words = [target]
    labels = list(dict.fromkeys(LABELS.get(w, w) for w in words))
    durations = re.findall(r"(\d+(?:\.\d+)?)\s*(分钟|秒)", text)
    seconds = None
    if len(durations) == 1:
        s, unit = durations[0]
        value = float(s) * (60 if unit == "分钟" else 1)
        if 0.1 <= value <= 86400:
            seconds = value
    elif not durations and type(raw.get("seconds")) in (int, float) and 0.1 <= raw["seconds"] <= 86400:
        seconds = raw["seconds"]
    rule = raw.get("rule")
    if rule not in (*RULES, "unsupported"):
        rule = None
    if re.search("停留|逗留|持续|连续|超过|滞留", text) or durations:
        rule = "dwell"
    elif re.search("进入|驶入|进区|闯入|走进", text):
        rule = "enter"
    elif re.search("出现|看到|检测到|发现|识别到|有人", text):
        rule = "appear"
    questions = []
    if (
        len(labels) > 1
        or len(durations) > 1
        or raw.get("rule") == "unsupported"
        or re.search(
            r"烟火|静止|逆行|离开|离区|没有|未出现|消失|不是|不要|同时|越线|数量|超过.*[艘辆人]|或者|并且|[2-9两三四五六七八九十]\s*[艘辆人]|\d+\s*个[人目标]|先.*再",
            text,
        )
        or (rule == "appear" and re.search("区域内|区内|区域里", text))
    ):
        rule = None
        questions.append("该需求可能涉及组合或其他条件，请拆成一条规则，或改用手工编排。")
    if not rule:
        questions.append("要判断全画面出现、从外进区，还是连续在区内？")
    if len(labels) != 1:
        questions.append("要识别哪个目标？请填写模型的类别名称或编号。")
    if rule == "dwell" and seconds is None:
        questions.append("同一目标需要连续在区内多长时间？")
    if rule in ("enter", "dwell"):
        questions.append("请选定机位后绘制区域。")
    return {
        "rule": rule,
        "label": labels[0] if len(labels) == 1 else "",
        "seconds": seconds,
        "questions": questions,
        "source": source,
    }


def build(name, pid, c):
    from flask import current_app
    from werkzeug.exceptions import Forbidden

    from extensions import db
    from models.ai_model import AiModel
    from security import current_user, has_perm
    from services.pipeline_preview import _camera
    from services.pipeline_runtime import _resolve_model_path
    from services.releases import require, verify

    if not isinstance(c, dict) or c.get("rule") not in tuple(RULES):
        raise ValueError("请选择一个支持的条件")
    rule, label = c["rule"], c.get("label")
    if not isinstance(label, str) or not re.fullmatch(r"[\w .-]{1,64}", label.strip()):
        raise ValueError("请填写一种类别名称或编号")
    label = label.strip()
    mid, cid = c.get("modelId"), c.get("cameraId")
    if type(mid) is not int or mid <= 0 or type(cid) is not int or cid <= 0:
        raise ValueError("请选择机位与模型")
    _camera(cid)
    if pid:
        asset = require(pid, mid, kind="model")
        verify(asset)
        key = asset.info.get("modelKey") or ""
        if asset.info.get("task") not in (None, "object-detection"):
            raise ValueError("请使用目标检测模型版本")
    else:
        if not has_perm(current_user(), "ai:model:list"):
            raise Forbidden("没有模型列表权限")
        model = db.session.get(AiModel, mid)
        if not model or model.status != "0" or model.task != "object-detection":
            raise ValueError("目标检测模型不可用")
        _resolve_model_path(current_app, mid, None)
        key = model.model_key or ""
    if key in ("ship-v1-job1", "ship-v2-job2") and label not in SHIPS + tuple(map(str, range(6))):
        raise ValueError("请填写船舶模型类别：" + "、".join(SHIPS))
    conf = c.get("conf")
    if type(conf) not in (int, float) or not 0.01 <= conf <= 1:
        raise ValueError("置信度范围为 0.01 到 1")
    cfg = {"releaseId" if pid else "modelId": mid, "conf": conf, "sampleFps": 4}
    if not pid:
        cfg["modelKey"] = key
    steps = [
        ("source.rtsp", {"cameraId": cid}),
        ("detect.yolo", cfg),
        ("logic.classes", {"classes": [label]}),
    ]
    if rule != "appear":
        points = c.get("region")
        if (
            not isinstance(points, list)
            or not 3 <= len(points) <= 64
            or any(
                not isinstance(p, list)
                or len(p) != 2
                or any(type(x) not in (float, int) or not 0 <= x <= 1 for x in p)
                for p in points
            )
        ):
            raise ValueError("请绘制 3 至 64 个点的区域")
        area = sum(x * v - y * u for (x, y), (u, v) in zip(points, points[1:] + points[:1]))
        if abs(area) < 1e-6:
            raise ValueError("区域面积过小，请重画")
        region = {"region": points}
        if rule == "dwell":
            duration = c.get("seconds")
            if type(duration) not in (int, float) or not 0.1 <= duration <= 86400:
                raise ValueError("请设置 0.1 到 86400 秒的连续在区时间")
            region["seconds"] = duration
        steps.extend([("track.bytetrack", {"activation": conf}), ("logic.zone_" + rule, region)])
    steps.extend([("logic.result", {"full": True}), ("output.image", {"render": True, "roi": True})])
    nodes = [
        {"id": f"n{i + 1}", "type": kind, "config": config, "position": {"x": i * 320, "y": 210}}
        for i, (kind, config) in enumerate(steps)
    ]
    return {
        "name": name,
        "projectId": pid,
        "nodes": nodes,
        "edges": [[a["id"], b["id"]] for a, b in itertools.pairwise(nodes)],
    }
