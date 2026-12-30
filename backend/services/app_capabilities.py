"""Delivery contract capabilities shared by the application center and device preflight."""
import re

from services import packing_sop

YOLO = "se7-yolo11-v1"
NATIVE = "se7-native-v1"
TARGETS = "se7-targets-v1"
NATIVE_RUNTIMES = (NATIVE, TARGETS)
SAM3_IDS = ("p5-native-sam3", "p5-native-sam3-seg")
REVIEW = "se7-review-v1"
GRAPH_RUNTIMES = (YOLO, REVIEW, packing_sop.RUNTIME, packing_sop.CUSTOM)
RUNTIMES = (*GRAPH_RUNTIMES, *NATIVE_RUNTIMES)


def validate_targets(engine, policy):
    """Keep signed labels in store.prompt canonical form. Never silently widen a list."""
    if engine not in ("sam3", "sam3_seg"):
        raise ValueError("仅 SAM3 检测或分割应用支持目标词限制")
    if (not isinstance(policy, dict) or set(policy) != {"default", "allowed", "editable"}
            or type(policy["editable"]) != bool):
        raise ValueError("请核对目标词范围与现场编辑权限")
    allowed, default = policy["allowed"], policy["default"]
    if (not isinstance(allowed, list) or not 1 <= len(allowed) <= 80
            or any(not isinstance(s, str) or not re.fullmatch(r"[a-z0-9 -]{1,40}", s)
                   or not re.search(r"[a-z0-9]", s) or s.strip() != s or "  " in s for s in allowed)
            or len(set(allowed)) != len(allowed)):
        raise ValueError("允许列表需有 1 至 80 个不同的目标，每项为 1 至 40 位小写英文、数字、空格或连字符")
    words = default.split(",") if isinstance(default, str) and len(default) <= 204 else []
    if not 1 <= len(words) <= 5 or len(set(words)) != len(words) or not set(words).issubset(allowed):
        raise ValueError("默认目标需从允许列表中选 1 至 5 个不同的词，用英文逗号分隔")


def describe(app):
    contract = app.get("Contract") or {}
    runtime, aid = contract.get("Runtime"), app.get("ID", "")
    if runtime not in RUNTIMES:
        raise ValueError("未知运行类型，请重新发布兼容版本")
    name, minimum, external = "专用检测", "", False
    uses = ["摄像头"]
    if runtime in (packing_sop.RUNTIME, packing_sop.CUSTOM):
        name = "工位 SOP"
        minimum = "7.8.0" if runtime == packing_sop.CUSTOM else "7.7.0"
        uses = ["工位摄像头", "现场标定"]
    elif runtime == REVIEW:
        name, minimum, external = "专用检测 + VLM 复核", "7.10.0", True
    elif runtime in NATIVE_RUNTIMES:
        if runtime == TARGETS and aid not in SAM3_IDS:
            raise ValueError("当前内置应用不支持目标词限制")
        minimum = "7.10.1" if runtime == TARGETS else "7.0.0"
        if aid.startswith("p5-native-mix-"):
            name, minimum, external = "YOLOv5 + SAM3 检测 + VLM 复核", "7.5.2", True
        elif aid == "p5-native-vlm" or aid.startswith("p5-native-vlm-"):
            name, uses, external = "VLM 视觉复核", ["定时巡检", "图片问答"], True
        elif aid in SAM3_IDS:
            name = "SAM3 实例分割" if aid.endswith("-seg") else "SAM3 开放词汇检测"
        elif aid == "p5-native-yolov5":
            name = "YOLOv5 高速检测"
        else:
            raise ValueError("内置应用类型不受支持")
    if runtime == TARGETS:
        name += " · 限定目标词"
        uses.append("图片与视频文件")
    elif runtime == YOLO or (runtime == NATIVE and not external):
        uses.append("图片与视频文件（盒端 ≥ 7.10.0）")
    return dict(name=name, uses=uses, minimum=minimum, external=external,
                models=len(set(app.get("Models", []))), chip=app.get("Chip", "BM1684X"))


def authorized_versions(org, pid):
    from services import publications as pub, v5_market
    accepted = v5_market.authorized(org, pid, list(pub.native_catalog()))
    # Legacy mixes have no signed target field and cannot inherit a restricted SAM3 pin.
    return {(a["ID"], a["Version"], a["Contract"]["Digest"]) for a in accepted
            if a["Contract"]["Runtime"] == NATIVE}


def choices(org, pid):
    """Select immutable platform profiles through the same market policy as delivery."""
    from services import publications as pub, releases
    versions = [m for m in pub.product_versions() if m["engine"] == "vlm"]
    allowed = authorized_versions(org, pid)
    result = []
    for m in versions:
        sha = releases.fingerprint(m)
        if (m["app"], m["version"], sha) not in allowed:
            continue
        model, = m["models"]
        vlm = model.removeprefix("native-vlm-") if m["app"] != "p5-native-vlm" else pub.NATIVE["vlm"][1]
        result.append(dict(app=m["app"], version=m["version"], digest=sha, vlm=vlm))
    return result


def verifier(org, pid, value):
    if (not isinstance(value, dict) or set(value) != {"app", "version", "digest", "vlm", "question", "editable"}
            or type(value["version"]) != int or type(value["editable"]) != bool):
        raise ValueError("请核对复核模型、版本和现场编辑权限")
    question = value["question"]
    if (not isinstance(question, str) or not question.strip() or len(question) > 240
            or not question.isprintable() or "rtsp://" in question.lower()):
        raise ValueError("复核问题须为 1 至 240 字的单行文本，不可包含摄像头地址")
    if not any(all(value[k] == v for k, v in choice.items()) for choice in choices(org, pid)):
        raise ValueError("复核模型未授权或版本已变更，请重新选择")
    return "native-" + value["vlm"] if value["app"] == "p5-native-vlm" else "native-vlm-" + value["vlm"]


def bind_review(manifest, review):
    """Bind the model family to the published version. Node URLs stay local."""
    if manifest["runtime"] != YOLO:
        raise ValueError("仅专用检测应用可选附加复核")
    nodes = {n["id"]: n["type"] for n in manifest["graph"]["nodes"]}
    inputs = [nodes[a] for a, b in manifest["graph"]["edges"] if nodes[b] == "sink.db"]
    if not inputs or any(n != "logic.alert" for n in inputs):
        raise ValueError("开启视觉复核时，事件输出必须由告警节点直接连接")
    family = verifier(manifest["org"], manifest["project"], review)
    manifest.update(runtime=REVIEW, review=review, models=sorted(set(manifest["models"]) | {family}))


def validate_manifest(m):
    if m.get("runtime") not in GRAPH_RUNTIMES:
        raise ValueError("运行类型不适用于已编排版本")
    if m["runtime"] == REVIEW:
        family = verifier(m["org"], m["project"], m.get("review"))
        if sorted({d["model"] for d in m["dependencies"]} | {family}) != m["models"]:
            raise ValueError("复核模型依赖已变化")
    elif "review" in m:
        raise ValueError("运行类型与复核设置不匹配")


def resource_deadline(pid, rid):
    """Use the longest valid grant path and the earliest expiration on that path."""
    from extensions import db
    from models.project import Grant, Release
    from services import releases
    asset = db.session.get(Release, rid)
    if not asset or asset.project == pid:
        return None
    paths = []
    for grant in Grant.query.filter_by(asset=rid, target=pid):
        if "deploy" not in grant.rights or not releases.accessible(grant):
            continue
        earliest = grant.expires
        while grant.parent:
            grant = db.session.get(Grant, grant.parent)
            earliest = min(earliest, grant.expires)
        paths.append(earliest)
    return max(paths).isoformat() + "Z" if paths else None
