"""Single-host, single EVA supervisor. Admission and cutovers are serialized."""

import os
import threading
import time
from datetime import datetime

from flask import current_app

from extensions import db
from models.camera import Camera
from models.pipeline import AiPipelineRun, AiPipelineVersion
from models.project import Activity, Binding
from services import pipeline_runtime as rt
from services.eva_catalog import MODELS
from services.eva_io import preflight
from services.pipeline_schema import validate_dag
from services.releases import fingerprint, require, verify

lock = threading.Lock()


def capacity(plans):
    from inference import _yolo_infer_settings

    if _yolo_infer_settings()[0] != "cuda":
        raise ValueError("当前推理未启用 CUDA，已阻止发布")
    try:
        import torch

        free, total = torch.cuda.mem_get_info(0)
        try:
            load = torch.cuda.utilization(0)
        except Exception:
            import subprocess

            # Same logical device as CUDA, even if CUDA_VISIBLE_DEVICES remaps indices.
            gpu = os.environ.get("CUDA_VISIBLE_DEVICES", "0").split(",")[0]
            load = int(
                subprocess.check_output(
                    ["nvidia-smi", "-i", gpu, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                    text=True,
                    timeout=3,
                ).strip()
            )
    except Exception as exc:
        raise ValueError("无法读取 GPU 0 空闲显存或利用率，检查 CUDA 和 NVML") from exc
    # Lower bounds for unprofiled models. Include a margin for concurrent training.
    need = sum(
        max(768, int(os.path.getsize(path) * 8 / (1024**2)))
        for plan in plans
        for path, _ in plan["models"].values()
    )
    available = int(free / 2**20) - max(1024, int(total / 2**20 * 0.15))
    if load >= 90 or available < need:
        raise ValueError(
            f"GPU 0 余量不足，可用 {available} MiB，预计需要 {need} MiB，负载 {load}%。请减少新增路数或错峰发布"
        )
    return dict(gpu=0, available=available, estimate=need, load=load)


def pinned(pid, norm, review=True):
    models = {}
    for key in norm["detectIds"]:
        cfg = norm["nodes"][key]["config"]
        if not cfg.get("releaseId"):
            raise ValueError(f"{key} 尚未绑定固定模型版本")
        a = require(pid, cfg["releaseId"], kind="model")
        if review:
            latest = (
                Activity.query.filter_by(project=pid, asset=a.id)
                .filter(Activity.action.in_(["允许试运行", "退回评估"]))
                .order_by(Activity.id.desc())
                .first()
            )
            if not latest or latest.action != "允许试运行":
                raise ValueError(f"{a.family} v{a.version} 尚未通过评估")
        models[key] = (str(verify(a)), a.info.get("modelKey") or f"release-{a.id}")
    return models


def prepare(pid, version_id, config, rollback=False):
    v = db.session.get(AiPipelineVersion, int(version_id))
    if not v or not v.pipeline or v.pipeline.status != "0":
        raise ValueError("应用版本已停用或不存在")
    dag = v.dag()
    if dag.get("projectId") != pid:
        raise ValueError("应用版本不属于此项目")
    from services.application_templates import check_target

    check_target(v, dag)
    cid = int(config["cameraId"])
    cam = db.session.get(Camera, cid)
    if not cam or cam.status == "1" or not cam.source:
        raise ValueError(f"相机 #{cid} 不可用")
    rt.camera_source(cam)
    for node in dag["nodes"]:
        cfg = node.setdefault("config", {})
        if node["type"] == "source.rtsp":
            cfg["cameraId"] = cid
        if node["type"] in MODELS:
            if config.get("region"):
                cfg["cameraRegion"] = config["region"]
            for name in ("conf", "sampleFps"):
                if config.get(name) is not None:
                    cfg[name] = float(config[name])
        if node["type"] in (
            "logic.roi",
            "logic.region_crop",
            "logic.count",
            "logic.zone_dwell",
            "logic.pixels",
            "logic.gray",
            "logic.cross_time",
            "logic.alert",
        ) and config.get("region"):
            cfg["region"] = config["region"]
    norm = validate_dag(dag, phase=3)
    if norm["mode"] != "classic":
        raise ValueError("跨镜任务请使用原运行入口")
    preflight(norm)
    models = pinned(pid, norm, not rollback)
    b = Binding.query.filter_by(pipeline=v.pipeline_id, camera=cid).first()
    if b and b.project != pid:
        raise ValueError("此应用和相机已归属别的项目")
    return dict(version=v.id, pipeline=v.pipeline_id, config=config, dag=dag, models=models, binding=b)


def live(record):
    return rt.get_session(record["key"]) if record else None


def launch(pid, plan):
    b = plan["binding"]
    cid = plan["config"]["cameraId"]
    if not b:
        b = Binding(project=pid, camera=cid, pipeline=plan["pipeline"])
        db.session.add(b)
        # The camera thread checks grants in its own session as soon as it starts.
        db.session.commit()
        plan["binding"] = b
    existing = live(b.candidate)
    if existing and existing.running:
        raise ValueError("已有试运行，请先停止或确认发布")
    sess = rt.start_run(
        app=current_app._get_current_object(),
        pipeline_id=b.pipeline,
        version_id=plan["version"],
        dag=plan["dag"],
        pinned=plan["models"],
        trial=True,
        binding=b.id,
    )
    b.candidate = dict(key=sess.run_key, version=plan["version"], config=plan["config"])
    db.session.add(
        AiPipelineRun(
            run_key=sess.run_key,
            pipeline_id=b.pipeline,
            version_id=sess.version_id,
            camera_id=cid,
            state="running",
            started_at=datetime.utcnow(),
        )
    )
    try:
        db.session.commit()
    except Exception:
        rt.stop_run(sess.run_key)
        raise
    return sess


def deactivate(record):
    if not record:
        return
    rt.stop_run(record["key"])
    row = AiPipelineRun.query.filter_by(run_key=record["key"]).first()
    if row:
        row.state = "stopped"
        row.stopped_at = datetime.utcnow()


def promote(b):
    candidate = live(b.candidate)
    if (
        not candidate
        or not candidate.running
        or not candidate.stats["frames"]
        or candidate.error
        or candidate.stats["sourceStalled"]
    ):
        raise ValueError("试运行尚无健康画面，请检查相机和推理结果")
    old = live(b.active)
    if old:
        old.trial = True
    before = b.active
    b.previous, b.active, b.candidate = b.active, b.candidate, None
    try:
        db.session.commit()
    except Exception:
        if old:
            old.trial = False
        raise
    candidate.trial = False
    deactivate(before)
    db.session.commit()


def replace(pid, plan):
    s = launch(pid, plan)
    until = time.monotonic() + 20
    while s.running and not s.error and not s.stats["frames"] and time.monotonic() < until:
        time.sleep(0.1)
    b = plan["binding"]
    try:
        promote(b)
    except Exception:
        db.session.rollback()
        if b.candidate and b.candidate["key"] == s.run_key:
            deactivate(b.candidate)
            b.candidate = None
            db.session.commit()
        raise


def execute(pid, data):
    action = data.get("action")
    if action in ("rollback", "stop", "abort"):
        b = Binding.query.filter_by(project=pid, id=data["binding"]).first_or_404()
        if action in ("stop", "abort") and data.get("runKey"):
            current = b.candidate if action == "abort" else b.active
            if not current or current["key"] != data["runKey"]:
                raise ValueError("实例已切换，请刷新后再操作")
        if action == "rollback":
            if not b.previous:
                raise ValueError("无历史稳定版本")
            plan = prepare(pid, b.previous["version"], b.previous["config"], True)
            capacity([plan])
            replace(pid, plan)
        elif action == "abort":
            deactivate(b.candidate)
            b.candidate = None
        else:
            deactivate(b.active)
            if b.active:
                b.previous = b.active
            b.active = None
        db.session.commit()
        return dict(binding=b.id)
    configs = data.get("cameras", [])
    if not 1 <= len(configs) <= 16 or len({int(c["cameraId"]) for c in configs}) != len(configs):
        raise ValueError("请选择 1 至 16 路不同相机")
    plans = [prepare(pid, data["version"], c) for c in configs]
    digest = fingerprint([p["dag"] for p in plans])
    for plan in plans:
        for s in rt.list_sessions():
            if (
                s["running"]
                and not s.get("bindingId")
                and s["pipelineId"] == plan["pipeline"]
                and s["cameraId"] == plan["config"]["cameraId"]
            ):
                raise ValueError("该应用仍在旧运行入口运行，请先确认迁移")
    if action == "check":
        return dict(digest=digest, **capacity(plans))
    if data.get("digest") != digest:
        raise ValueError("配置变化，请重新预检")
    first = plans[0]
    if action == "trial":
        capacity([first])
        session = launch(pid, first)
        first["binding"].candidate = dict(first["binding"].candidate, digest=digest)
        db.session.commit()
        return dict(key=session.run_key)
    if action != "publish" or data.get("confirm") is not True:
        raise ValueError("请明确确认本次批量发布")
    b = first["binding"]
    if (
        not b
        or not b.candidate
        or b.candidate.get("digest") != digest
        or b.candidate["key"] != data.get("trialKey")
    ):
        raise ValueError("请先在第一路相机试运行当前配置")
    capacity(plans[1:])
    promote(b)
    completed = [b.camera]
    for plan in plans[1:]:
        try:
            replace(pid, plan)
        except Exception as exc:
            db.session.rollback()
            return dict(completed=completed, paused=plan["config"]["cameraId"], error=str(exc))
        completed.append(plan["config"]["cameraId"])
    return dict(completed=completed)
