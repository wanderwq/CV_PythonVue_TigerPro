"""Bounded single-scene zoom passes using only the selected vision provider."""

import io
import json

from PIL import Image
from werkzeug.exceptions import BadGateway

from services import vl_boxes as boxes
from services import vl_rules as rules

# Full frame, four overlapping crops, one optional context confirmation, one shared
# structured-output retry and the existing box review, all within one deadline.
MAX_REQUESTS = 8
LABELS = rules.PPE[rules.HELMET]
FIRE_LABELS = ("独立烟雾", "独立明火")


def validate_facts(check, scene):
    # A valid but ambiguous scene is distinct from a broken output schema.
    facts = check["facts"]
    if scene["code"] == rules.HELMET:
        if facts["颜色不符"] and scene["params"]["安全帽颜色"] == "不限颜色":
            raise BadGateway("帽色与参数不一致")
        return
    schema = rules.SCHEMAS[rules.FIRE]
    if (
        not isinstance(facts, dict)
        or facts.keys() != schema.keys()
        or any(
            not isinstance(facts[k], list) or any(v not in choices for v in facts[k])
            for k, choices in schema.items()
        )
    ):
        raise BadGateway("烟火来源字段无效")


def people_prompt(scene, extra):
    return (
        scene["prompt"]
        + " 参数 "
        + json.dumps(scene["params"], ensure_ascii=False)
        + "。补充要求："
        + (extra or "无")
        + "。分前后排逐个定位每个人的头，检查远处和边缘。只有身体局部而头顶在图外的不要列出。"
        "每人仅一项，label 必须是已戴安全帽、未戴安全帽、颜色不符、无法判断之一。"
        "不限颜色时不得填颜色不符。普通帽子按未戴处理。注意弯腰、背对镜头时露出的彩色硬质帽壳。头部遮挡按参数跳过或填无法判断。"
        "戴帽者仅框安全帽外壳，从帽顶至帽沿，不含脸。未戴者只框整个头部到下巴，不含肩。"
        "box_2d 是本图 0-1000 整数 [左,上,右,下]，无法定位用 null。"
        '只返回 JSON {"people":[{"box_2d":[左,上,右,下],"label":"类别","note":"颜色或证据，十字内"}]}。'
        "无人时 people 为空数组，不要输出统计或重复目标。"
    )


FIRE_GUIDE = (
    "先独立检查地表、植被与山脊的远处小烟羽，再查明火。即使看不见火焰，"
    "从窄小源头升起并散开的局部白烟仍属独立烟雾，标注烟羽本身。"
    "仅有灯光星芒、光晕、镜头眩光或高空云朵，不作为火焰或烟雾。"
    "多个分离火点分别紧贴实际火光边缘定位。"
)

FIRE_PROMPT = (
    "在这个局部区域中定位所有微小的烟团、烟柱或火苗。"
    "沿地表、山脊、房顶寻找浅白色羽状物，天空中的云、灯、倒影、雾、夕阳不算。"
    "不要求烟雾下有明火。仅提出候选，另有全景复核。"
    '逐个用 0-1000 坐标，label 只用烟雾或火焰，严格输出 {"objects":[{"box_2d":[左,上,右,下],"label":"烟雾"}]}，无则 {"objects":[]}。'
)


def parse(obj, helmet):
    key = "people" if helmet else "objects"
    entries = obj.get(key) if isinstance(obj, dict) else None
    if not isinstance(entries, list) or len(entries) > 200:
        raise BadGateway("目标清单无效")
    targets = []
    for item in entries:
        if not isinstance(item, dict) or not isinstance(item.get("label"), str):
            raise BadGateway("目标类别缺失")
        label = item["label"]
        if not helmet:
            label = {
                "火焰": "独立明火",
                "明火": "独立明火",
                "烟雾": "独立烟雾",
                "烟羽": "独立烟雾",
            }.get(label, label)
        if label not in (LABELS if helmet else FIRE_LABELS):
            raise BadGateway("目标类别无效")
        box = item.get("box_2d")
        if "box_2d" not in item or (box is not None and not boxes.valid_box(box)):
            raise BadGateway("目标坐标无效")
        note = item.get("note")
        target = {
            "label": label,
            "evidence": note[:120] if isinstance(note, str) and note.strip() else label,
            "bbox": box,
        }
        if box and any(
            t["bbox"] and boxes.same_box(t["bbox"], box, 0.85) for t in targets
        ):
            continue
        targets.append(target)
    return targets


def tiles(image):
    with Image.open(io.BytesIO(image)) as frame:
        w, h = frame.size
        if min(w, h) < 160:
            return
        for y in (0, 0.4):
            for x in (0, 0.4):
                rect = (
                    round(x * w),
                    round(y * h),
                    round((x + 0.6) * w),
                    round((y + 0.6) * h),
                )
                crop = frame.crop(rect)
                scale = min(3, max(1, 896 / max(crop.size)))
                if scale > 1:
                    crop = crop.resize(
                        tuple(round(v * scale) for v in crop.size),
                        Image.Resampling.LANCZOS,
                    )
                buf = io.BytesIO()
                crop.save(buf, "JPEG", quality=93)
                yield (
                    buf.getvalue(),
                    [n * 1000 / frame.size[i % 2] for i, n in enumerate(rect)],
                )


def project(target, rect):
    b = target["bbox"]
    if not b or b == [0, 0, 1000, 1000]:
        return None
    # Truncated at an internal seam: let the overlapping neighbour decide.
    if any(
        rect[i] > 0 and b[i] < 12 or rect[i + 2] < 1000 and b[i + 2] > 988
        for i in (0, 1)
    ):
        return None
    box = [
        round(rect[i % 2] + n * (rect[i % 2 + 2] - rect[i % 2]) / 1000)
        for i, n in enumerate(b)
    ]
    if not boxes.valid_box(box):
        return None
    return dict(target, bbox=box, region=[round(n) for n in rect])


def near(a, b):
    overlap = boxes.intersection(a, b)
    return boxes.same_box(a, b, 0.28) or overlap > 0.65 * min(
        boxes.area(a), boxes.area(b)
    )


def head_shape(b, aspect):
    # Test in pixel coordinates, so portrait and panoramic images agree.
    ratio = (b[2] - b[0]) * aspect / (b[3] - b[1])
    return 0.48 <= ratio <= 2.8


def merge_people(full, local, aspect):
    """Prefer close-ups of small heads; do not count overlapping tiles twice."""
    merged = []
    for t in local:
        if head_shape(t["bbox"], aspect) and not any(
            near(t["bbox"], u["bbox"]) for u in merged
        ):
            merged.append(t)
    # Coarse and zoomed predictions are two observations of the same person.
    # Match one-to-one, including when the two classifications disagree.
    free = set(range(len(merged)))
    for t in full:
        a = t["bbox"]
        if not a:
            continue
        if not head_shape(a, aspect):
            # Never replace a head with a full-height person proposal.
            if not any(u["bbox"] and near(a, u["bbox"]) for u in merged) and not any(
                u["label"] == t["label"] for u in merged
            ):
                merged.append(dict(t, bbox=None, originalBox=a))
            continue
        candidates = [i for i in free if near(a, merged[i]["bbox"])]
        if candidates:
            i = max(candidates, key=lambda j: boxes.intersection(a, merged[j]["bbox"]))
            free.remove(i)
            if boxes.area(a) > 60000 or merged[i]["label"] == rules.UNKNOWN:
                merged[i] = t
        elif not any(u["bbox"] and near(a, u["bbox"]) for u in merged):
            merged.append(t)
    for t in full:
        if not t["bbox"] and sum(u["label"] == t["label"] for u in merged) < sum(
            u["label"] == t["label"] for u in full
        ):
            merged.append(t)
    if len(merged) > 200:
        raise BadGateway("目标数量超限")
    return merged or full


def people_result(targets, scene):
    params = scene["params"]
    if params["头部遮挡"] == "跳过该目标":
        targets = [t for t in targets if t["label"] != rules.UNKNOWN]
    facts = {label: sum(t["label"] == label for t in targets) for label in LABELS}
    evidence = "逐人核对：" + "，".join(f"{k} {n} 人" for k, n in facts.items())
    return {
        "checks": [{"code": rules.HELMET, "facts": facts, "evidence": evidence}],
        "targets": targets,
    }


def _confirm(obj):
    ids = obj.get("confirmed") if isinstance(obj, dict) else None
    if not isinstance(ids, list) or not all(
        type(i) is int and 1 <= i <= 8 for i in ids
    ):
        raise BadGateway("烟火复核格式无效")
    return ids


def refine_fire(result, local, scene, confirm):
    check = result["checks"][0]
    facts = check["facts"]
    if not local or not isinstance(facts, dict):
        return
    candidates = []
    for t in local:
        smoke = t["label"] == "独立烟雾"
        if scene["params"]["检查类型"] == ("仅明火" if smoke else "仅烟雾"):
            continue
        if any(
            near(t["bbox"], u["bbox"]) and t["label"] == u["label"] for u in candidates
        ):
            continue
        if any(u["bbox"] and near(t["bbox"], u["bbox"]) for u in result["targets"]):
            continue
        candidates.append(t)
    if not candidates:
        return
    candidates = candidates[:8]
    hints = [(i, t["label"], t["bbox"]) for i, t in enumerate(candidates, 1)]
    ids = confirm(
        "结合全景独立核实候选 [编号,类别,0-1000坐标]。"
        + FIRE_GUIDE
        + "排除云雾、蒸汽、灯光、晚霞、反射、焊接及工业火炬。位置或类别不符、不确定一律剔除。"
        '只返回 JSON {"confirmed":[确认的整数编号]}，无则空数组。'
        + json.dumps(hints, ensure_ascii=False),
        _confirm,
    )
    for i, t in enumerate(candidates, 1):
        if i not in ids or len(result["targets"]) >= 200:
            continue
        kind = "烟雾来源" if t["label"] == "独立烟雾" else "火焰来源"
        if t["label"] not in facts[kind]:
            facts[kind].append(t["label"])
        result["targets"].append(t)
        status, reason = rules.decide(scene, facts)
        check.update(
            status=status,
            reason=reason,
            evidence=f"【{reason}】分区发现，全图复核确认。" + t["evidence"],
        )
        result["status"] = status


def _head_check(obj):
    decision = obj.get("center") if isinstance(obj, dict) else None
    if decision not in ("未戴", "戴帽", "非头部", "不清楚"):
        raise BadGateway("头部复核结果无效")
    return decision


def check_isolated(frame, merged, ask, stats):
    # A single crop-only violation can be a hand or a sleeve at the tile edge.
    # Recenter it with surrounding context before counting it as a person.
    bare = [t for t in merged if t["label"] == "未戴安全帽"]
    if len(bare) != 1 or "region" not in bare[0]:
        return
    item = bare[0]
    l, t, r, b = [v * frame.size[i % 2] / 1000 for i, v in enumerate(item["bbox"])]
    x, y = (l + r) / 2, (t + b) / 2
    radius = 2 * max(r - l, b - t)
    if (
        radius < 6
        or radius > 768
        or x < radius / 2
        or y < radius / 2
        or frame.width - x < radius / 2
        or frame.height - y < radius / 2
    ):
        return
    crop = frame.crop(
        (round(x - radius), round(y - radius), round(x + radius), round(y + radius))
    )
    buf = io.BytesIO()
    crop.resize((512, 512), Image.Resampling.LANCZOS).save(buf, "JPEG", quality=93)
    answer = ask(
        buf.getvalue(),
        "只核实正中央四分之一宽高的小区域，忽略旁边的人。若中心是手、肩膀、躯干、其他物体或背景则为非头部。"
        "若中心是人的头部，区分确实未戴工业安全帽、戴帽或不清楚。"
        '只返回 {"center":"未戴/戴帽/非头部/不清楚 中选一"}',
        _head_check,
    )
    stats["headCheck"] = answer
    if answer == "非头部":
        merged.remove(item)
    elif answer != "未戴":
        item.update(label=rules.UNKNOWN, evidence="局部复核与首次定位不一致，请核实")


def zoom(image, task, result, ask, normalize, stats):
    scene = task["scenes"][0]
    helmet = scene["code"] == rules.HELMET
    targets = result["targets"]
    if helmet:
        if 0 < len(targets) <= 2 and all(
            t["bbox"] and boxes.area(t["bbox"]) > 35000 for t in targets
        ):
            return
    elif result["status"] == "命中" and any(
        t["bbox"] and boxes.area(t["bbox"]) > 40000 for t in targets
    ):
        return
    local = []
    prompt = task["prompt"] if helmet else FIRE_PROMPT
    for crop, rect in tiles(image):
        found = ask(crop, prompt, lambda obj: parse(obj, helmet))
        stats["tiles"] += 1
        for t in found:
            mapped = project(t, rect)
            if mapped:
                local.append(mapped)
    if helmet and local:
        if scene["params"]["头部遮挡"] == "跳过该目标":
            local = [t for t in local if t["label"] != rules.UNKNOWN]
        with Image.open(io.BytesIO(image)) as frame:
            merged = merge_people(targets, local, frame.width / frame.height)
            if not any(t["label"] == "未戴安全帽" for t in targets):
                check_isolated(frame, merged, ask, stats)
        if scene["params"]["头部遮挡"] == "跳过该目标":
            merged = [t for t in merged if t["label"] != rules.UNKNOWN]
        reviewed = normalize(people_result(merged, scene), task)
        for dest, origin in zip(reviewed["targets"], merged):
            if "region" in origin:
                dest["region"] = origin["region"]
        validate_facts(reviewed["checks"][0], scene)
        result.update(reviewed)
    elif not helmet:
        refine_fire(result, local, scene, lambda p, decode: ask(image, p, decode))
