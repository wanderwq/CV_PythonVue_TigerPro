#!/usr/bin/env python3
"""CLI and MCP stdio transport for the same fixed set of platform operations."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
import visual
import workflow
from client import Client, Error, read_image, save_result, setup

FILE = {"type": "string", "description": "用户指定的本地图片绝对路径，图像将上传到大小模型协同平台"}
MODEL = {"type": "integer", "minimum": 1, "description": "已登记模型的数字 ID，可先用 models 查询"}
CONF = {"type": "number", "minimum": 0, "maximum": 1, "default": 0.25}
WAIT = {"type": "integer", "minimum": 0, "maximum": 120, "default": 0, "description": "最多等待秒数，0 表示立即返回"}
OCR = {"file": FILE, "det": dict(MODEL, description="文字检测模型 ID"), "rec": dict(MODEL, description="文字识别模型 ID")}
TOOLS = {
    **workflow.TOOLS,
    **visual.TOOLS,
    "health": ("检查平台 Open API 连通性，无需密钥", {}, []),
    "capabilities": ("核验当前应用凭据并查询授权范围", {}, []),
    "models": ("按关键字查已启用的模型及编号，列表包含多种任务", {
        "keyword": {"type": "string", "default": ""},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 30}}, []),
    "detect": ("上传用户指定的一张图片做目标检测，默认保存带框图。异步可用 job 查结果", {
        "file": FILE, "model": MODEL, "conf": CONF,
        "draw": {"type": "boolean", "default": True},
        "async": {"type": "boolean", "default": False}, "wait": WAIT}, ["file", "model"]),
    "compare": ("将同一图片按相同阈值交给两个目标检测模型，各返回一份结果和带框图", {
        "file": FILE, "first": MODEL, "second": MODEL, "conf": CONF}, ["file", "first", "second"]),
    "job": ("查询本应用已提交的异步推理任务，完成后下载结果", {
        "id": {"type": "string", "pattern": "^[a-f0-9]{32}$"}, "wait": WAIT}, ["id"]),
    "ocr": ("使用一对文字检测与识别模型读取本地图片中的文字", OCR, list(OCR)),
    "water": ("使用一对 RapidOCR 模型读取水尺，ratio 为可选水面纵坐标占图高的比例", {
        **OCR, "ratio": {"type": "number", "minimum": 0, "maximum": 1}}, list(OCR)),
}


def validate(name, args):
    if name not in TOOLS or not isinstance(args, dict):
        raise Error("工具或参数格式不正确")
    _, fields, required = TOOLS[name]
    if set(args) - set(fields) or set(required) - set(args):
        raise Error("请检查参数，必填项为 " + ", ".join(required))
    cleaned = {}
    for key, schema in fields.items():
        if key not in args and "default" not in schema:
            continue
        val = args.get(key, schema.get("default"))
        allowed = {"boolean": (bool,), "number": (int, float), "integer": (int,), "string": (str,), "object": (dict,)}
        if type(val) not in allowed[schema["type"]]:
            raise Error("参数类型错误 " + key)
        if type(val) is str:
            if len(val) > 4096 or "\0" in val or ("pattern" in schema and not re.fullmatch(schema["pattern"], val)):
                raise Error("参数格式错误 " + key)
        elif type(val) in (int, float) and not schema.get("minimum", 0) <= val <= schema.get("maximum", 2147483647):
            raise Error("参数超出范围 " + key)
        cleaned[key] = val
    if "ratio" in cleaned and not 0 < cleaned["ratio"] < 1:
        raise Error("水面比例必须大于 0 且小于 1")
    if name == "detect" and cleaned["wait"] and not cleaned["async"]:
        raise Error("指定 wait 时请开启 async")
    if name == "compare" and cleaned["first"] == cleaned["second"]:
        raise Error("请选择两个不同的模型编号")
    return cleaned


def poll(client, job_id, wait):
    try:
        data, rid = client.job(job_id, wait)
    except Error as exc:
        raise Error(f"保留任务号 {job_id}，稍后用 job 查询。{exc}") from None
    result = dict(data, jobId=job_id, requestId=rid)
    return save_result(result) if data.get("status") == "succeeded" else result


def run(name, args):
    params = validate(name, args)
    if name == "actions":
        return workflow.details()
    client = Client()
    if name in visual.TOOLS:
        return visual.execute(client, name, params)
    if name == "workflow":
        return workflow.execute(client, **params)
    if name == "health":
        data, rid = client.call("/health")
        return {"status": data.get("status"), "version": data.get("version"), "requestId": rid,
                "endpoint": client.endpoint, "credentialsConfigured": client.keys.is_file() or
                bool(os.getenv("AI_PLATFORM_API_KEY") and os.getenv("AI_PLATFORM_APP_ID"))}
    if name == "capabilities":
        data, rid = client.call("/capabilities")
        return {"scopes": data["scopes"], "requestId": rid}
    if name == "models":
        rows = client.models(params["keyword"])
        return {"total": len(rows), "models": rows[:params["limit"]]}
    if name == "job":
        return poll(client, params["id"], params["wait"])

    image = read_image(params["file"])
    if name in ("ocr", "water"):
        fields = {"detId": params["det"], "recId": params["rec"]}
        if "ratio" in params:
            fields["waterYRatio"] = params["ratio"]
        path = "/vision/ocr" if name == "ocr" else "/water/read"
        data, rid = client.call(path, fields, image)
        return save_result(dict(data, requestId=rid, **fields))

    def detect(model):
        fields = {"modelId": model, "conf": params["conf"], "draw": int(params.get("draw", True)),
                  "async": int(params.get("async", False))}
        data, rid = client.call("/vision/detect", fields, image)
        if fields["async"]:
            if not re.fullmatch("[a-f0-9]{32}", data.get("jobId", "")):
                raise Error("平台未返回有效的任务号")
            if params["wait"]:
                data = poll(client, data["jobId"], params["wait"])
            return dict(data, modelId=model, conf=fields["conf"], submissionId=rid)
        return save_result(dict(data, modelId=model, conf=fields["conf"], requestId=rid))

    if name == "detect":
        return detect(params["model"])
    result = []
    for model in (params["first"], params["second"]):
        try:
            result.append(detect(model))
        except Error as exc:
            result.append({"modelId": model, "error": str(exc)})
    return {"results": result, "partialOrFailed": any("error" in item for item in result)}


def dispatch(msg):
    def fail(code, message):
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": code, "message": message}}

    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return fail(-32600, "Invalid Request")
    if "id" not in msg:
        return None
    method, params = msg["method"], msg.get("params", {})
    if not isinstance(params, dict):
        return fail(-32602, "Invalid params")
    if method == "initialize":
        versions = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
        v = params.get("protocolVersion")
        result = {"protocolVersion": v if v in versions else versions[0],
                  "serverInfo": {"name": "ai-platform", "version": "2.3.0"}, "capabilities": {"tools": {}}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": "platform_" + key, "description": label, "inputSchema": {
            "type": "object", "additionalProperties": False, "properties": fields, "required": required}}
            for key, (label, fields, required) in TOOLS.items()]}
    elif method == "tools/call":
        tool = params.get("name")
        if not isinstance(tool, str) or not tool.startswith("platform_") or tool[9:] not in TOOLS:
            return fail(-32602, "Unknown tool")
        try:
            args = params.get("arguments", {})
            if isinstance(args, dict) and "file" in args and (not isinstance(args["file"], str) or
                                                             not Path(args["file"]).is_absolute()):
                raise Error("MCP 需要绝对图片路径")
            data = run(tool[9:], args)
            failed = data.get("status") in ("error", "failed", "cancelled") or data.get("partialOrFailed", False)
            text = json.dumps(data, ensure_ascii=False)
        except Error as exc:
            failed, text = True, str(exc)
        except Exception:
            failed, text = True, "请求失败，请检查配置、文件权限和平台响应"
        result = {"isError": failed, "content": [{"type": "text", "text": text}]}
    else:
        return fail(-32601, "Method not found")
    return {"jsonrpc": "2.0", "id": msg["id"], "result": result}


def serve():
    for line in sys.stdin.buffer:
        try:
            response = dispatch(json.loads(line))
        except (ValueError, RecursionError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description="大小模型协同平台 Open API")
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("setup", "mcp", "mcp-config"):
        subs.add_parser(name)
    for name, (desc, props, required) in TOOLS.items():
        sub = subs.add_parser(name, help=desc)
        for key, schema in props.items():
            if schema["type"] == "boolean":
                sub.add_argument("--" + key, action=argparse.BooleanOptionalAction, default=argparse.SUPPRESS)
            else:
                sub.add_argument("--" + key, required=key in required, default=argparse.SUPPRESS,
                                 type={"string": str, "integer": int, "number": float, "object": json.loads}[schema["type"]],
                                 help=schema.get("description"))
    args = vars(parser.parse_args())
    action = args.pop("command")
    if action == "mcp":
        return serve()
    if action == "mcp-config":
        result = {"mcpServers": {"ai-platform": {
            "command": sys.executable, "args": [str(Path(__file__).resolve()), "mcp"]}}}
    elif action == "setup":
        if not sys.stdin.isatty():
            raise Error("请在本机交互式终端配置，无需向聊天窗口发送密钥")
        result = setup()
    else:
        result = run(action, args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") in ("failed", "error", "cancelled") or result.get("partialOrFailed"):
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except Error as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, KeyError, TypeError, EOFError, AttributeError):
        sys.exit("调用失败，请检查本机配置、文件权限或平台响应")
