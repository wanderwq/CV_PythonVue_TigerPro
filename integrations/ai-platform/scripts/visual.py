"""Qwen-VL only. Never follow URLs, fetch camera streams or retry paid calls."""

import json
import subprocess
import uuid
from pathlib import Path

from client import Error, image_type, read_image, save_result

TASK = {
    "type": "object",
    "description": '任务如 {"scenes":[{"code":"VL_HELMET_001"}],"logic":"OR"}，详见 vl_catalog，可用 extra 提问、roi 指定区域',
}
TOKEN = {
    "type": "string",
    "pattern": "^[0-9a-f]{32}$",
    "description": "本密钥提交编号，32 位小写十六进制，分析时留空将自动生成",
}
CONFIRM = {
    "type": "boolean",
    "default": False,
    "description": "仅在用户明确确认本次操作后传 true",
}
TOOLS = {
    "vl_catalog": ("Qwen-VL 算法目录、参数选项和已配置模型，不调用云端", {}, []),
    "vl_preview": (
        "预览大模型场景、提示词与复核设置，不上传图片或调用云端",
        {"task": TASK},
        ["task"],
    ),
    "vl_analyze": (
        "用户确认后将一张本地图片、抓拍或视频指定帧交给云端 Qwen-VL，可能多次计费。超时先查编号",
        {
            "file": {
                "type": "string",
                "description": "用户指定的本地图片或视频绝对路径",
            },
            "at": {
                "type": "number",
                "minimum": 0,
                "maximum": 86400,
                "description": "本地视频取帧秒数，需安装 FFmpeg。图片不填",
            },
            "task": TASK,
            "submission": TOKEN,
            "confirm": CONFIRM,
        },
        ["file", "task"],
    ),
    "vl_records": (
        "按时间倒序查本密钥的分析记录，before 用上页返回值",
        {"before": {"type": "integer", "minimum": 1}},
        [],
    ),
    "vl_record": (
        "按提交编号查状态，完成后保存分析结果和可用的带框图，不重复推理",
        {"submission": TOKEN},
        ["submission"],
    ),
    "vl_review": (
        "用户确认后按最新 revision 保存人工复核，index 从 0 开始，无目标时填 0",
        {
            "submission": TOKEN,
            "revision": {"type": "integer", "minimum": 1},
            "index": {"type": "integer", "minimum": 0, "maximum": 199},
            "decision": {
                "type": "string",
                "enum": ["确认判断", "判断有误", "无法判断"],
            },
            "note": {"type": "string", "default": ""},
            "confirm": CONFIRM,
        },
        ["submission", "revision", "index", "decision"],
    ),
}
SCOPES = {
    "vl:read": ["vl_catalog", "vl_preview", "vl_records", "vl_record"],
    "vl:analyze": ["vl_analyze"],
    "vl:review": ["vl_review"],
}


def _frame(file, at):
    path = Path(file).expanduser()
    if (
        path.is_symlink()
        or not path.is_file()
        or path.suffix.lower() not in {".mov", ".mp4", ".mkv", ".webm", ".avi"}
    ):
        raise Error("请选择本地 MP4、MOV、MKV、WebM 或 AVI 视频")
    try:
        # Restrict demuxers and protocols so playlists cannot cause network requests.
        return subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,webm,avi",
                "-ss",
                str(at),
                "-i",
                str(path.absolute()),
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                "-vf",
                "scale=1920:1920:force_original_aspect_ratio=decrease",
                "-q:v",
                "2",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ],
            check=True,
            timeout=30,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise Error(
            "取帧失败，请检查 FFmpeg、视频格式和时间点，或改用本地截图"
        ) from None


def execute(client, name, args):
    if name in ("vl_analyze", "vl_review") and not args["confirm"]:
        raise Error(
            "请先取得用户明确确认。云端分析会发送指定画面并可能产生多次费用，复核会写入记录"
        )
    if name == "vl_catalog":
        data, rid = client.call("/vl/catalog")
    elif name == "vl_preview":
        data, rid = client.call("/vl/preview", payload=args["task"])
    elif name == "vl_records":
        data, rid = client.call(
            "/vl/records"
            + ("?before=" + str(args["before"]) if "before" in args else "")
        )
    elif name == "vl_record":
        data, rid = client.call("/vl/records/" + args["submission"])
    elif name == "vl_review":
        data, rid = client.call(
            "/vl/records/" + args["submission"] + "/review",
            method="PUT",
            payload={k: v for k, v in args.items() if k != "submission"},
        )
    else:
        task = args["task"].copy()
        if "at" in args:
            raw = _frame(args["file"], args["at"])
            task["source"] = "video"
            task.setdefault("name", f"视频 {args['at']} 秒")
        else:
            raw = read_image(args["file"])
        if (
            len(raw) > 12 * 1024 * 1024
            or not raw
            or image_type(raw) not in ("jpeg", "png", "webp")
        ):
            raise Error("请指定有效时间点或提供 12 MiB 以内的 JPEG、PNG 或 WebP")
        token = args.get("submission") or uuid.uuid4().hex
        fields = {
            "confirm": "yes",
            "submissionId": token,
            "task": json.dumps(task, ensure_ascii=False, allow_nan=False),
        }
        try:
            data, rid = client.call("/vl/analyze", fields, raw, timeout=155)
        except Error as exc:
            raise Error(
                f"{exc}。提交编号 {token}，先用 vl_record 查询，不要自动重发"
            ) from None
    data["requestId"] = rid
    if name in ("vl_analyze", "vl_record") and data["state"] == "completed":
        save_result(data)
        # Leave the full prompt in local JSON, not the agent context.
        data.pop("snapshot", None)
    return data
