"""Run SadTalker with a private working directory for each request."""
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

RUNTIME = Path(__file__).resolve().parents[2] / "runtime"
WEIGHTS = (
    "checkpoints/SadTalker_V0.0.2_256.safetensors",
    "checkpoints/mapping_00229-model.pth.tar",
    "gfpgan/weights/alignment_WFLW_4HG.pth",
    "gfpgan/weights/detection_Resnet50_Final.pth",
)


def render(model_dir, image_path, audio_path, out_path, progress_cb=None):
    root = Path(os.getenv("SADTALKER_ROOT") or RUNTIME / "SadTalker").resolve()
    runner = Path(__file__).with_name("sadtalker_runner.py")
    model = Path(model_dir).resolve()
    if not (root / "src/utils/init_path.py").is_file() or not shutil.which("ffmpeg"):
        raise RuntimeError("请先安装 SadTalker 推理代码和 FFmpeg")
    for name in WEIGHTS:
        if not (model / name).is_file():
            raise RuntimeError(f"数字人缺少权重 {name}，请在模型管理中补齐")
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(root), str(root.parent / "talker-libs")])
    env["OMP_NUM_THREADS"] = "4"
    if env.get("SADTALKER_GPU"):
        env["CUDA_VISIBLE_DEVICES"] = env["SADTALKER_GPU"]
    target = Path(out_path).resolve()
    with tempfile.TemporaryDirectory(prefix="sad-", dir=target.parent) as tmp:
        work = Path(tmp)
        # SadTalker resolves face detector weights relative to its working directory.
        (work / "gfpgan").symlink_to(model / "gfpgan", target_is_directory=True)
        cmd = [sys.executable, "-u", str(runner), str(root), str(model),
               str(Path(image_path).resolve()), str(Path(audio_path).resolve())]
        stage = 0
        with (work / "render.log").open("w") as log, subprocess.Popen(
            cmd, cwd=tmp, env=env, stdout=log, stderr=subprocess.STDOUT,
        ) as proc:
            try:
                while proc.poll() is None:
                    marker = work / "stage"
                    if marker.exists():
                        value = marker.read_text().strip()
                        if value.isdigit() and int(value) > stage:
                            stage = int(value)
                            if progress_cb:
                                progress_cb(stage, 5)
                    try:
                        proc.wait(timeout=0.6)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if proc.poll() is None:
                    proc.kill()
        result = work / "output.mp4"
        if proc.returncode or not result.is_file() or not result.stat().st_size:
            with (work / "render.log").open("rb") as log:
                log.seek(max(0, os.fstat(log.fileno()).st_size - 2000))
                detail = log.read().decode(errors="replace")
            logging.getLogger(__name__).error("SadTalker failed: %s", detail)
            for key, hint in (
                ("No face detected", "未检测到人脸，请换用清晰的单人正脸照"),
                ("Invalid portrait", "无法读取图片，请上传有效的单人正脸照"),
                ("Invalid audio", "无法解析音频，请使用至少 1 秒的有效语音"),
                ("CUDA unavailable", "数字人 GPU 不可用，请检查 CUDA 环境"),
                ("out of memory", "显存不足，请缩短音频或稍后重试"),
            ):
                if key in detail:
                    raise RuntimeError(hint)
            raise RuntimeError("SadTalker 渲染失败，请查看后台任务日志")
        result.replace(target)
        if progress_cb:
            progress_cb(5, 5)
