"""Run VibeVoice with its own Transformers 4.x dependencies."""
import json
import os
from pathlib import Path
import subprocess
import sys


def synthesize(model_dir, text, speaker):
    env = os.environ.copy()
    deps = Path(env.pop("VIBEVOICE_DEPS_DIR")).resolve()
    if not (deps / "transformers").is_dir():
        raise RuntimeError("VIBEVOICE_DEPS_DIR 中缺少 Transformers 4.x")
    env["PYTHONPATH"] = str(deps)
    env.setdefault("OMP_NUM_THREADS", "6")
    env.setdefault("HF_HUB_ETAG_TIMEOUT", "2")
    if env.get("VIBEVOICE_OFFLINE") == "1":
        env["HF_HUB_OFFLINE"] = "1"
    payload = json.dumps([str(Path(model_dir).resolve()), text, speaker])
    result = subprocess.run(
        [sys.executable, "-m", "services.vibevoice_runner"],
        cwd=Path(__file__).resolve().parents[1], env=env,
        input=payload, stdout=subprocess.PIPE, text=True, timeout=900, check=True,
    )
    return json.loads(result.stdout)


if __name__ == "__main__":
    from contextlib import redirect_stdout

    with redirect_stdout(sys.stderr):
        from inference import synthesize_speech_vibevoice

        model_dir, text, speaker = json.load(sys.stdin)
        if not isinstance(speaker, str) or "/" in speaker or "\\" in speaker:
            raise ValueError("无效的预设音色名")
        output = synthesize_speech_vibevoice(model_dir, text, speaker)
    json.dump(output, sys.stdout)
