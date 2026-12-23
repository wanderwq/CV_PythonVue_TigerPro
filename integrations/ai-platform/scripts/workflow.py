"""Fixed Open API operations shared by the Skill CLI and MCP. No arbitrary URLs."""
import base64
import io
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import quote, urlencode
import zipfile

from visual import SCOPES as VL_SCOPES
from client import Error, image_type, read_image, save_result

ROOT = "/x/ai/"
DATA = "training/datasets"
DS = DATA + "/{datasetId}"
JOB = "training/jobs/{jobId}"
PROJECT = "projects/{projectId}"
APP = "pipeline/{appId}"
HP = "baseModel epochs batch imgsz workers patience enhancedAug hsv_h hsv_s hsv_v degrees translate scale fliplr mosaic mixup copy_paste flipud perspective shear erasing cos_lr"
OPS = {}


def op(name, path, required="", optional="", method="GET", *, confirm=False):
    keys = re.findall(r"{(\w+)}", path)
    OPS[name] = dict(path=path, method=method, required=keys + required.split(),
                     optional=optional.split(), confirm=confirm)


def write(name, path, required="", optional="", method="POST"):
    op(name, path, required, optional, method, confirm=True)


op("access", "catalog")
op("projects", "projects")
op("project", PROJECT)
write("project_create", "projects", "name")
op("formats", DATA + "/formats")
op("datasets", DATA, optional="pageNum pageSize name projectId")
op("dataset", DS)
write("dataset_delete", DS, "confirmName", method="DELETE")
op("model", "model/{modelId}")
write("model_edit", "model/{modelId}", optional="modelName category description", method="PUT")
write("model_delete", "model/{modelId}", "confirmName", method="DELETE")
write("dataset_create", DATA, "name format", "projectId classNames splitRatio description")
write("dataset_edit", DS, optional="name classNames splitRatio description", method="PUT")
write("upload", DS + "/upload", "file")
write("frames", DS + "/extract-frames", "file frameInterval maxFrames", "startSec endSec")
op("samples", DS + "/annotate/samples", optional="offset limit")
op("sample", DS + "/annotate/image/{stem}")
op("labels", DS + "/annotate/labels/{stem}")
op("suggest", DS + "/annotate/image/{stem}", "modelId", "conf mapping")
write("labels_save", DS + "/annotate/labels/{stem}", "boxes", "overwrite", "PUT")
op("quality", DS + "/quality/analyze", optional="mode", method="POST")
write("build", DS + "/build")
write("snapshot", PROJECT + "/data", "datasetId", "family parent negative")
write("fork", PROJECT + "/fork/{assetId}")
op("bases", "training/base-models")
op("jobs", "training/jobs", optional="status pageNum pageSize")
op("job", JOB)
op("progress", JOB + "/progress")
op("logs", JOB + "/logs", optional="offset limit type")
write("job_create", "training/jobs", "datasetId jobName device", HP + " revisionFamily nextNumber parentNumber revisionNote channelMap")
write("project_job", PROJECT + "/jobs", "snapshotId jobName device", HP + " parentModelId")
write("start", JOB + "/start")
write("resume", JOB + "/resume", optional="workers")
write("cancel", JOB + "/cancel")
write("validate", JOB + "/validate")
op("validation", JOB + "/validate-progress")
op("job_test", JOB + "/test", "file", "conf", "POST")
write("register", JOB + "/deploy", "modelName modelKey category version", "description")
op("families", "model/version-options")
op("history", "model/{modelId}/versions")
write("family_create", "model/{modelId}/versions", "name")
write("project_model", PROJECT + "/models", "jobId", "family")
write("evaluate", PROJECT + "/compare", "models dataset split device")
write("review", PROJECT + "/review", "report asset approve reason")
write("recommend", "model/{modelId}/versions/{number}/recommend", "reason")
op("templates", "pipeline/application-templates")
op("nodes", "pipeline/node-types")
op("apps", "pipeline/applications")
op("app", APP)
op("versions", APP + "/versions")
op("intent", "pipeline/applications/intent", "text", method="POST")
op("draft_preview", "pipeline/applications", "name chip templateId", "projectId condition", "POST")
write("app_create", "pipeline/applications", "name chip templateId", "projectId condition")
op("check", "pipeline/validate", "dag", method="POST")
write("app_save", APP, "dag expectedVersion", "remark", "PUT")
write("bind", APP, "expectedVersion", "releaseId modelId cameraId node conf remark", "PUT")
op("app_test", APP, "file", "node", "POST")

TOOLS = {
    "actions": ("查看从数据上传到应用创建的操作、必填项和确认要求，离线可用", {}, []),
    "workflow": ("执行一项平台操作。先查 platform_actions。写入仅在用户授权后传 confirm=true，删除先展示编号和名称，等用户逐项确认，confirmName 必须完全匹配。创建任务不启动，应用不发布", {
        "action": {"type": "string", "enum": list(OPS)},
        "params": {"type": "object", "description": "操作参数，文件使用本机绝对路径，ID 使用整数"},
        "confirm": {"type": "boolean", "default": False}}, ["action"]),
}


def details():
    return {"actions": {key: {k: v for k, v in spec.items() if k in ("required", "optional", "confirm")}
                        for key, spec in OPS.items()}}


def positive(value):
    return type(value) is int and 0 < value <= 2147483647


def validate(action, params, confirm):
    spec = OPS.get(action)
    if not spec or not isinstance(params, dict):
        raise Error("请用 actions 查看操作和参数")
    missing = set(spec["required"]) - params.keys()
    extra = params.keys() - set(spec["required"] + spec["optional"])
    if missing or extra:
        raise Error(f"缺少参数 {sorted(missing)}，多余参数 {sorted(extra)}")
    if spec["confirm"] and confirm is not True:
        raise Error(f"{action} 会修改平台或占用计算资源。请先获得用户授权，再传 confirm=true")
    for key, v in params.items():
        if (key.endswith("Id") and key != "templateId") or key in ("parent", "report", "asset", "dataset", "revisionFamily", "nextNumber", "number",
                                         "parentNumber", "pageNum", "maxFrames", "frameInterval", "limit"):
            if not positive(v):
                raise Error(key + " 必须是正整数")
        if key in ("negative", "overwrite", "approve", "enhancedAug", "cos_lr") and type(v) is not bool:
            raise Error(key + " 必须是布尔值")
        if key in ("offset", "expectedVersion") and (type(v) is not int or v < 0):
            raise Error(key + " 必须是非负整数")
        if key in ("name", "modelKey", "modelName", "confirmName", "jobName", "file", "category", "version", "reason", "stem") and (
                not isinstance(v, str) or not v.strip()):
            raise Error(key + " 不得为空")
    for key, low, high in (("epochs", 1, 500), ("batch", 1, 128), ("imgsz", 320, 1280), ("workers", 0, 16),
                           ("patience", 1, 200), ("pageSize", 1, 100)):
        if key in params and (type(params[key]) is not int or not low <= params[key] <= high):
            raise Error(f"请检查 {key} 范围 {low} 到 {high}")
    for key in ("conf", "splitRatio"):
        if key in params and (type(params[key]) not in (float, int) or not 0 < params[key] < 1):
            raise Error(key + " 应在 0 与 1 之间")
    if "file" in params and not Path(params["file"]).is_absolute():
        raise Error("请使用本地文件的绝对路径")
    if "device" in params and not re.fullmatch("cpu|[0-9]+", str(params["device"])):
        raise Error("设备须为 cpu 或一个 GPU 编号")
    if "templateId" in params and not isinstance(params["templateId"], str):
        raise Error("templateId 须为模板目录返回的字符串")
    if "channelMap" in params:
        channels = params["channelMap"]
        if not isinstance(channels, list) or not channels or any(type(i) is not int or i < -1 for i in channels):
            raise Error("请按数据集类别顺序提供通道编号，未知用 -1")
    if "parentNumber" in params and not all(k in params for k in ("revisionFamily", "nextNumber")):
        raise Error("微调需要 revisionFamily 和 nextNumber")
    if "revisionFamily" in params and "nextNumber" not in params:
        raise Error("请先查 families，填写当前系列的 nextNumber")
    if params.get("format", "").strip().lower() == "import":
        raise Error("请上传本地数据")
    if "classNames" in params:
        names = params["classNames"]
        if (not isinstance(names, list) or not names or any(not isinstance(s, str) or not s.strip() for s in names)
                or len(set(names)) != len(names)):
            raise Error("类别必须是非空且不重复的字符串列表")
    if action == "model_edit" and not params.keys() & {"modelName", "category", "description"}:
        raise Error("请提供需要修改的模型名称、分类或描述")
    if action == "evaluate":
        ids = params["models"]
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 2 or not all(map(positive, ids))
                or len(set(ids)) != len(ids) or params["split"] not in ("val", "test") or str(params["device"]) not in ("0", "cpu")):
            raise Error("评估需要 1 到 2 个不同的项目模型版本，val 或 test 划分，以及设备 0 或 cpu")
    if "stem" in params and (params["stem"] == "." or ".." in params["stem"] or re.search(r"[/\\%?#\x00-\x1f]", params["stem"])):
        raise Error("请使用样本列表返回的单段 stem")
    if "dag" in params and not isinstance(params["dag"], dict):
        raise Error("dag 应为对象")


MAX_FILE = 128 * 1024 * 1024


def upload(path, frames):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE:
        raise Error("请选择最大 128 MiB 的普通文件，大数据集请分批上传 ZIP")
    ext = path.suffix.lower()
    if frames and ext not in (".mp4", ".avi", ".mov", ".mkv"):
        raise Error("请选择视频文件")
    if not frames and ext not in (".zip", ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".xml", ".txt", ".yaml", ".yml"):
        raise Error("请选择 ZIP、图片、XML、TXT 或 YAML")
    raw = path.read_bytes()
    if not raw or len(raw) > MAX_FILE:
        raise Error("文件为空或过大")
    if ext == ".zip":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                files = [i for i in z.infolist() if not i.is_dir()]
                if not files or sum(i.file_size for i in files) > 1024 ** 3:
                    raise Error("ZIP 为空或解压后超过 1 GiB")
                for item in files:
                    name = item.filename.replace(chr(92), "/")
                    if name.startswith("/") or ".." in name or item.flag_bits & 1:
                        raise Error("压缩包包含不安全路径或加密文件")
        except zipfile.BadZipFile:
            raise Error("无效的 ZIP") from None
    if ext in (".jpg", ".jpeg", ".png", ".bmp", ".webp"):
        image_type(raw)
    if ".." in path.name or re.search(r'[\x00-\x1f"\\]', path.name):
        raise Error("请先简化文件名")
    # The server sanitizes multipart names to ASCII. Preserve image/label pairs.
    stem = path.stem if re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", path.stem) else (
        "sample-" + hashlib.sha256(path.stem.encode()).hexdigest()[:20])
    return raw, ("file", stem + ext, "application/octet-stream")


def suggestions(prediction, classes, mapping):
    width, height = prediction.get("width"), prediction.get("height")
    if not positive(width) or not positive(height) or not isinstance(mapping, dict):
        raise Error("模型未返回原图尺寸，或类别映射不是对象")
    boxes, unmapped = [], set()
    for det in prediction["detections"]:
        original = det["className"]
        label = mapping.get(original, original)
        if label not in classes:
            unmapped.add(original)
            continue
        x1, y1, x2, y2 = det["bbox"]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(width, x2), min(height, y2)
        if x2 > x1 and y2 > y1:
            boxes.append(dict(className=label, cx=(x1+x2)/(2*width), cy=(y1+y2)/(2*height),
                              w=(x2-x1)/width, h=(y2-y1)/height))
    return dict(boxes=boxes, unmapped=sorted(unmapped), saved=False)


def check_labels(params, existing):
    boxes = params["boxes"]
    if not isinstance(boxes, list) or not boxes:
        raise Error("请提供非空框列表，此操作不清空标签")
    if existing["boxes"] and not params.pop("overwrite", False):
        raise Error("已有标注。请获得覆盖授权后传 overwrite=true 和完整框列表")
    params.pop("overwrite", None)
    for box in boxes:
        if (not isinstance(box, dict) or set(box) != {"className", "cx", "cy", "w", "h"}
                or box["className"] not in existing["classNames"]):
            raise Error("每个框须含已有类别 className 和 cx、cy、w、h 四个归一化数值")
        for center, size in (("cx", "w"), ("cy", "h")):
            c, s = box[center], box[size]
            if not all(type(v) in (float, int) and math.isfinite(v) and 0 < v <= 1 for v in (c, s)):
                raise Error("框坐标或大小无效")
            if c-s/2 < -1e-6 or c+s/2 > 1+1e-6:
                raise Error("标注框超出图像边界")


def select(dag, kind, node):
    candidates = [n for n in dag["nodes"] if n["type"] == kind and (not node or n["id"] == node)]
    if len(candidates) != 1:
        raise Error("无法唯一定位节点 " + kind + "，请查看编排并指定 node 或使用 app_save")
    return candidates[0]


def prepare_save(client, path, action, params):
    current, _ = client.call(path)
    if current["currentVersion"] != params.pop("expectedVersion"):
        raise Error("应用版本已经变化，请重新读取编排")
    if action == "bind":
        dag = current["dag"]
        project = dag.get("projectId")
        field = "releaseId" if project else "modelId"
        if set(params).intersection({"releaseId", "modelId"}) != {field}:
            raise Error("当前应用只接受 " + field)
        mid = params[field]
        if project:
            asset, _ = client.call(ROOT + "projects/" + str(project))
            if not any(a["kind"] == "model" and a["id"] == mid for a in asset["assets"]):
                raise Error("项目不可用此模型版本")
        elif not any(r["id"] == mid and r["task"] == "object-detection" for r in client.models()):
            raise Error("请使用已登记且启用的目标检测模型")
        cfg = select(dag, "detect.yolo", params.get("node")).setdefault("config", {})
        for k in ("modelKey", "modelId", "releaseId"):
            cfg.pop(k, None)
        cfg[field] = mid
        if "conf" in params:
            cfg["conf"] = params["conf"]
        if any(n["type"] == "source.rtsp" for n in dag["nodes"]) or "cameraId" in params:
            if "cameraId" not in params:
                raise Error("请明确指定 cameraId，不能直接使用模板示例机位")
            select(dag, "source.rtsp", None)["config"]["cameraId"] = params["cameraId"]
        params = dict(dag=dag, remark=params.get("remark", "绑定检测模型"))
    client.call(ROOT + "pipeline/validate", payload={"dag": params["dag"]})
    return params


def execute(client, action, params=None, confirm=False):
    if params is None:
        params = {}
    validate(action, params, confirm)
    spec = OPS[action]
    data = params.copy()
    pattern = spec["path"]
    values = {k: quote(str(data.pop(k)), safe="") for k in re.findall(r"{(\w+)}", pattern)}
    path = ROOT + pattern.format(**values)
    method = spec["method"]
    if "device" in data:
        data["device"] = str(data["device"])
    if action == "access":
        catalog, rid = client.call("/catalog")
        permissions = {}
        for domain in catalog["domains"]:
            for endpoint in domain["endpoints"]:
                rule = re.sub(r"<[^>]+>", "{}", endpoint["openPath"])
                permissions[endpoint["method"], rule] = endpoint
        missing = {k: v for k, v in VL_SCOPES.items() if k not in catalog["scopes"]}
        unavailable = []
        for name, operation in OPS.items():
            if name == "access":
                continue
            rule = "/openapi/v1" + ROOT + re.sub(r"{[^}]+}", "{}", operation["path"])
            if name == "app_test":
                rule = "/openapi/v1" + ROOT + "pipeline/preview"
            endpoint = permissions.get((operation["method"], rule))
            if not endpoint:
                unavailable.append(name)
            elif not endpoint["granted"]:
                missing.setdefault(endpoint.get("ownScope") or endpoint["scope"], []).append(name)
        return dict(missing=missing, unavailable=unavailable, scopes=catalog["scopes"],
                    note="仅检查主接口授权，组合操作还需关联接口权限和项目访问权", requestId=rid)
    if method == "DELETE":
        item, _ = client.call(path)
        name = item.get("modelName") if action == "model_delete" else item.get("name")
        if item.get("ownedByMe") is not True:
            raise Error("只能删除当前密钥创建的资源，归属不明请联系管理员")
        if not name or name != data.get("confirmName") or item.get("id") != params.get("modelId", params.get("datasetId")):
            raise Error("名称或编号不一致，已停止删除。请重新展示资源并取得用户确认")
        data.update(confirm=True, confirmId=item["id"])
    if action in ("sample", "suggest"):
        raw, rid = client.call(path, binary=True)
        if action == "sample":
            return save_result(dict(imageBase64=base64.b64encode(raw).decode(), requestId=rid))
        existing, _ = client.call(path.replace("/annotate/image/", "/annotate/labels/"))
        prediction, rid = client.call("/vision/detect", dict(modelId=data["modelId"], draw=1,
                                                            conf=data.get("conf", 0.4)), raw)
        item = suggestions(prediction, existing["classNames"], data.get("mapping", {}))
        return save_result(dict(item, requestId=rid, stem=params["stem"], existing=existing["boxes"],
                                imageBase64=prediction.get("imageBase64")))
    if action == "labels_save":
        existing, _ = client.call(path)
        check_labels(data, existing)
    if action == "samples":
        result, rid = client.call(path)
        start, limit = data.get("offset", 0), min(data.get("limit", 50), 200)
        result["total"] = len(result["samples"])
        result["samples"] = result["samples"][start:start+limit]
    elif action in ("upload", "frames"):
        raw, info = upload(data.pop("file"), action == "frames")
        result, rid = client.call(path, data, raw, file_info=info, timeout=600)
        if "saved" in result and not result["saved"]:
            raise Error("平台未保存文件，请检查文件名、后缀和数据集格式")
    elif action == "evaluate":
        result, rid = client.call(path, fields=data, timeout=1800)
    elif action in ("job_test", "app_test"):
        raw = read_image(data.pop("file"))
        if action == "job_test":
            kind = image_type(raw)
            result, rid = client.call(path, data, raw, file_info=("image", "image."+kind, "image/"+kind))
        else:
            app, _ = client.call(path)
            dag = app["dag"]
            node = data.get("node") or select(dag, "output.image", None)["id"]
            result, rid = client.call(ROOT + "pipeline/preview", dict(dag=json.dumps(dag), node=node), raw)
            result["imageBase64"] = result.pop("image")
        return save_result(dict(result, requestId=rid))
    elif method == "GET":
        result, rid = client.call(path + ("?" + urlencode(data) if data else ""))
    else:
        if action == "draft_preview":
            data["previewOnly"] = True
        if action in ("app_save", "bind"):
            data = prepare_save(client, path, action, data)
        result, rid = client.call(path, method=method, payload=data, timeout=600)
    return {"data": result, "requestId": rid, "action": action}
