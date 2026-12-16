#!/usr/bin/env bash
# 在项目根目录运行 bash deploy/backend/setup-sadtalker.sh
# 基础环境为 Linux、FFmpeg、Python 3.12、CUDA PyTorch、torchvision、NumPy 1.26、
# SciPy、Pillow、OpenCV、PyYAML、imageio、imageio-ffmpeg、tqdm 和 requests。
# 权重由模型管理中的 Linly-Talker 单独提供。配置 SADTALKER_GPU 指定卡号或 UUID。
set -euo pipefail
cd "$(dirname "$0")/../.."
python_bin="${PYTHON_BIN:-.venv/bin/python}"
runtime="$PWD/runtime"
rev=cd4c0465ae0b54a6f85af57f5c65fec9fe23e7f8
command -v ffmpeg >/dev/null
"$python_bin" -c 'import torch; assert torch.cuda.is_available(), "CUDA unavailable"'
if [[ -e "$runtime/SadTalker" || -e "$runtime/talker-libs" ]]; then
  echo "检测到现有运行环境，跳过安装以免覆盖。" >&2
  exit 1
fi
mkdir -p "$runtime"
staging=$(mktemp -d "$runtime/.sad-XXXXXXXX")
git init -q "$staging/source"
git -C "$staging/source" fetch --depth=1 --filter=blob:limit=2000000 https://github.com/OpenTalker/SadTalker.git "$rev"
git -C "$staging/source" checkout "$rev" -- src LICENSE inference.py requirements.txt
# 只使用基础头像渲染，延迟加载可选的 GFPGAN 增强模块。
(
  cd "$staging/source"
  sed -i 's/np.float, copy=False/float, copy=False/' src/face3d/util/my_awing_arch.py
  sed -i 's/Image.ANTIALIAS/Image.Resampling.LANCZOS/;s/raise .can not detect the landmark from source image./raise ValueError("No face detected")/' src/utils/croper.py
  sed -i 's/np.array(\[w0, h0, s, t\[0\], t\[1\]\])/np.array([w0, h0, np.asarray(s).item(), *t.flatten()])/' src/face3d/util/preprocess.py
  sed -i '/^from gfpgan import GFPGANer/d; /    restorer = GFPGANer/i\    from gfpgan import GFPGANer' src/utils/face_enhancer.py
)
"$python_bin" -m pip install --no-deps --target "$staging/talker-libs" -r deploy/backend/requirements.sadtalker.txt
PYTHONPATH="$staging/source:$staging/talker-libs" "$python_bin" -c 'from src.utils.preprocess import CropAndExtract; from src.facerender.animate import AnimateFromCoeff; from src.test_audio2coeff import Audio2Coeff'
mkdir "$staging/SadTalker"
mv "$staging/source"/{src,LICENSE,inference.py,requirements.txt} "$staging/SadTalker/"
mv "$staging"/{SadTalker,talker-libs} "$runtime/"
echo "SadTalker 已安装。请在模型管理中检查 Linly-Talker 权重，随后访问 /console/ai/talker。"
