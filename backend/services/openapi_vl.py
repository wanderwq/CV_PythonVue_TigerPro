"""Credential-private, explicitly consented Qwen-VL operations. No console bridge."""

import base64
import hashlib
import io
import json
import re
import time
from datetime import datetime
from functools import wraps

from extensions import db
from flask import g, request
from models.vl import OpenVLRecord
from PIL import Image, ImageDraw, ImageFont
from security_open import open_error, open_ok, require_open_scope
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    HTTPException,
    NotFound,
    ServiceUnavailable,
    TooManyRequests,
)

from services import vl_analysis as engine
from services.asset_access import key_owner
from services.vl_catalog import BUILTINS, GROUPS
from services.vl_rules import HELMET


def _resolve(code, version):
    if code not in BUILTINS or version not in (None, "V1.0"):
        raise BadRequest("请选择目录中的内置算法和版本")
    return dict(BUILTINS[code], version="V1.0")


def compile_frame(data):
    data = engine.mapping(data).copy()
    allowed = {
        "scenes",
        "logic",
        "extra",
        "format",
        "roi",
        "options",
        "verifyBoxes",
        "enhance",
        "source",
        "name",
    }
    if set(data) - allowed or set(engine.mapping(data.get("options", {}))) - (
        engine.DEFAULTS.keys() - {"frames"}
    ):
        raise BadRequest("不支持的任务参数。每次只分析一张本地图片或已提取的画面")
    scenes = data.setdefault("scenes", [])
    if not isinstance(scenes, list) or any(
        set(engine.mapping(s)) - {"code", "version", "params"} for s in scenes
    ):
        raise BadRequest("场景格式错误")
    data.setdefault("verifyBoxes", True)
    data.setdefault("enhance", len(scenes) == 1 and scenes[0].get("code") == HELMET)
    if any(type(data[k]) is not bool for k in ("verifyBoxes", "enhance")):
        raise BadRequest("复核和增强开关应为布尔值")
    task = engine.compile_task(data, _resolve, engine.DEFAULTS)
    source = data.get("source", "image")
    if source not in ("image", "video", "camera"):
        raise BadRequest("来源仅可标记为 image、video 或 camera")
    cfg = engine.provider()
    return dict(
        task,
        source=source,
        name=engine.string(data.get("name", "画面"), 180, "来源名称"),
        model=cfg[1] if cfg else None,
    )


def annotated(raw, targets):
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    boxes = [(i, t) for i, t in enumerate(targets, 1) if t.get("bbox")]
    if not boxes:
        return raw
    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 16
        )
        labels = True
    except OSError:
        font, labels = ImageFont.load_default(), False
    w, h = image.size
    out = Image.new("RGB", (w + 300, max(h, 26 * len(boxes) + 10)), "#112139")
    out.paste(image)
    draw = ImageDraw.Draw(out)
    used = []
    for pos, (idx, t) in enumerate(boxes):
        color = ("#5af2ce", "#ffd261", "#62caff", "#ff9182")[pos % 4]
        x, y, r, b = [
            min(n - 1, round(v * n / 1000)) for v, n in zip(t["bbox"], (w, h, w, h))
        ]
        draw.rectangle((x, y, r, b), outline=color, width=2)
        # Numbered tags and a separate legend leave the detection area readable.
        for tx, ty in (
            (x, y - 23),
            (r - 36, y - 23),
            (x, b),
            (r - 36, b),
            (x, y),
            (r - 36, b - 23),
        ):
            if (
                0 <= tx <= w - 36
                and 0 <= ty <= h - 23
                and all(abs(tx - a) >= 36 or abs(ty - c) >= 23 for a, c in used)
            ):
                draw.rectangle((tx, ty, tx + 35, ty + 22), fill=color)
                draw.text((tx + 2, ty), str(idx), fill="#112139", font=font)
                used.append((tx, ty))
                break
        label = t["label"][:14] if labels else ""
        draw.text((w + 10, 5 + pos * 26), f"{idx}  {label}", font=font, fill=color)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def _records():
    return OpenVLRecord.query.filter_by(owner=key_owner(g.open_api_key))


def _find(submission):
    if not re.fullmatch("[0-9a-f]{32}", submission):
        raise BadRequest("提交编号应为 32 位小写十六进制")
    return _records().filter_by(submission_id=submission).first()


def _summary(row):
    return {
        "recordId": row.id,
        "submissionId": row.submission_id,
        "state": row.state,
        "created": row.created.isoformat(timespec="seconds"),
        "revision": row.revision,
        "name": row.snapshot["name"],
        "source": row.snapshot["source"],
        "model": row.snapshot["model"],
        "scenes": [s["code"] for s in row.snapshot["scenes"]],
        "status": row.result.get("status"),
    }


def _detail(row):
    data = _summary(row)
    data.update(snapshot=row.snapshot, reviews=row.reviews, result=row.result.copy())
    if row.state == "completed" and row.snapshot["format"] != "JSON":
        data["result"]["imageBase64"] = base64.b64encode(
            annotated(row.image, row.result["targets"])
        ).decode()
    return data


def _replay(row, digest):
    if not row or row.digest != digest:
        raise Conflict("编号已用于其他图片或任务")
    if row.state != "completed":
        raise Conflict("该编号已有记录，请查询状态，勿重复提交")
    return _detail(row)


def _analyze():
    if request.form.get("confirm") != "yes":
        raise BadRequest("请先确认向云端发送指定画面，可能产生费用")
    try:
        task = compile_frame(json.loads(request.form.get("task", "")))
    except ValueError as exc:
        raise BadRequest("任务必须是 JSON 对象") from exc
    file = request.files.get("file")
    if not file or len(list(request.files.items(multi=True))) != 1:
        raise BadRequest("请上传一张图片")
    token = request.form.get("submissionId", "")
    previous = _find(token)
    image = engine.prepare_image(file.stream, task["roi"])
    digest = hashlib.sha256(
        json.dumps(task, sort_keys=True).encode() + image
    ).hexdigest()
    if previous:
        return _replay(previous, digest)
    if not task["model"]:
        raise ServiceUnavailable("尚未配置大模型应用 API")
    owner = key_owner(g.open_api_key)
    row = OpenVLRecord(
        owner=owner, submission_id=token, digest=digest, snapshot=task, image=image
    )
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _replay(_find(token), digest)
    # Release the connection during cloud inference. Load the audit identifiers first.
    _ = g.open_app.app_id
    db.session.remove()
    started = time.monotonic()
    try:
        result = engine.analyze(image, task)
        result["elapsedMs"] = round((time.monotonic() - started) * 1000)
    except Exception:
        saved = OpenVLRecord.query.filter_by(owner=owner, submission_id=token).one()
        saved.state = "failed"
        db.session.commit()
        raise
    saved = OpenVLRecord.query.filter_by(owner=owner, submission_id=token).one()
    saved.state, saved.result = "completed", result
    db.session.commit()
    return _detail(saved)


def _scope(scope):
    def protect(fn):
        @require_open_scope(scope)
        @wraps(fn)
        def handle(*args, **kwargs):
            try:
                if scope not in g.open_app.scope_list():
                    raise Forbidden("大模型功能需要显式授权")
                return open_ok(fn(*args, **kwargs))
            except HTTPException as exc:
                db.session.rollback()
                return open_error(exc.code, exc.code, exc.description, "vl_error")

        return handle

    return protect


def register_vl_routes(bp):
    @bp.get("/vl/catalog")
    @_scope("vl:read")
    def vl_catalog():
        cfg = engine.provider()
        return {
            "model": cfg[1] if cfg else None,
            "groups": GROUPS,
            "formats": engine.FORMATS,
            "options": {k: v for k, v in engine.DEFAULTS.items() if k != "frames"},
            "scenes": [_resolve(code, None) for code in BUILTINS],
        }

    @bp.post("/vl/preview")
    @_scope("vl:read")
    def vl_preview():
        return compile_frame(request.get_json(silent=True))

    @bp.post("/vl/analyze")
    @_scope("vl:analyze")
    def vl_analyze():
        if not engine.slots.acquire(blocking=False):
            raise TooManyRequests("视觉服务繁忙，请稍后重试")
        try:
            return _analyze()
        finally:
            engine.slots.release()

    @bp.get("/vl/records")
    @_scope("vl:read")
    def vl_records():
        rows = _records()
        if "before" in request.args:
            before = request.args.get("before", type=int)
            if not before or before < 1:
                raise BadRequest("分页编号无效")
            rows = rows.filter(OpenVLRecord.id < before)
        rows = rows.order_by(OpenVLRecord.id.desc()).limit(21).all()
        return {
            "records": [_summary(r) for r in rows[:20]],
            "before": rows[19].id if len(rows) > 20 else None,
        }

    @bp.get("/vl/records/<submission>")
    @_scope("vl:read")
    def vl_record(submission):
        row = _find(submission)
        if not row:
            raise NotFound("未找到本密钥的分析记录")
        return _detail(row)

    @bp.put("/vl/records/<submission>/review")
    @_scope("vl:review")
    def vl_review(submission):
        row = _find(submission)
        if not row:
            raise NotFound("未找到本密钥的分析记录")
        data = engine.mapping(request.get_json(silent=True))
        if data.get("confirm") is not True:
            raise BadRequest("请明确确认复核操作")
        if (
            row.state != "completed"
            or type(data.get("revision")) is not int
            or row.revision != data["revision"]
        ):
            raise Conflict("记录未完成或已更新，请重新查询")
        idx = data.get("index")
        if type(idx) is not int or not 0 <= idx < max(1, len(row.result["targets"])):
            raise BadRequest("复核目标无效")
        if data.get("decision") not in ("确认判断", "判断有误", "无法判断"):
            raise BadRequest("复核意见无效")
        row.reviews = {
            **row.reviews,
            str(idx): {
                "decision": data["decision"],
                "note": engine.string(data.get("note", ""), 500, "备注", False),
                "at": datetime.now().isoformat(timespec="seconds"),
            },
        }
        try:
            db.session.commit()
        except StaleDataError as exc:
            raise Conflict("复核记录已更新，请重新打开") from exc
        return dict(_summary(row), reviews=row.reviews)
