"""Reproducible evidence from a verified YOLO detection snapshot."""
import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageStat
import yaml
from services import releases as rel


def report(asset):
    root = rel.verify(asset).parent
    manifest = json.loads((root / "manifest.json").read_text())
    labels = Counter()
    scales = Counter()
    sizes, light = [], []
    images = [item for item in sorted(manifest["files"]) if item.startswith("images/")]
    for i, name in enumerate(images):
        label = (root / "labels" / Path(name).relative_to("images")).with_suffix(".txt")
        for line in label.read_text(encoding="utf-8-sig").splitlines():
            if line.strip():
                k, _, _, w, h = line.split()
                labels[int(k)] += 1
                area = float(w) * float(h) * 100
                sizes.append(area)
                scales["小" if area < 1 else "中" if area < 10 else "大"] += 1
        if i < 128:
            try:
                with Image.open(root / name) as im:
                    if im.width * im.height <= 16000000:
                        im.thumbnail((64, 64))
                        light.append(ImageStat.Stat(im.convert("L")).mean[0])
            except (OSError, Image.DecompressionBombError):
                pass
    counts = asset.info["counts"]
    groups = manifest.get("sourceGroups", {})
    return {
        "样本量": f"训练 {counts['train']} / 验证 {counts['val']} / 测试 {counts['test']}",
        "细粒度": f"每图平均 {len(sizes)/len(images):.2f} 个标注目标" if images else None,
        "分散度": f"{len(groups)} 个独立拍摄来源" if groups else None,
        "类别均衡": " · ".join(f"{c} {labels[i]}" for i, c in enumerate(manifest["classes"])),
        "尺寸均衡": " · ".join(f"{k} {scales[k]}" for k in ("小", "中", "大")) if sizes else None,
        "完整度": f"{len(images)} 对图像和标签已通过摘要校验",
        "目标尺寸": f"平均占画面 {sum(sizes)/len(sizes):.2f}%" if sizes else None,
        "光照": f"平均灰度 {sum(light)/len(light):.1f} / 255，采样 {len(light)} 张" if light else None,
    }


def fixture(dest):
    """Opt-in tiny camera-free dataset for an isolated deployment without published assets."""
    files = {}
    classes = ["指示灯"]
    counts = dict(train=2, val=1, test=1)
    from PIL import ImageDraw
    for split, count in counts.items():
        for i in range(count):
            n = len(files) // 2
            image = Image.new("RGB", (96, 96), (32, 38, 45))
            x = 24 + n * 16
            ImageDraw.Draw(image).ellipse((x-12, 36, x+11, 59), fill=(46, 186, 92))
            for kind, suffix in [("images", "png"), ("labels", "txt")]:
                f = dest / kind / split / f"fixture{n}.{suffix}"
                f.parent.mkdir(parents=True, exist_ok=True)
                if kind == "images":
                    image.save(f)
                else:
                    f.write_text(f"0 {x/96} 0.5 0.25 0.25\n")
                files[f.relative_to(dest).as_posix()] = rel.sha(f)
    manifest = dict(files=files, classes=classes)
    (dest / "manifest.json").write_text(json.dumps(manifest))
    (dest / "data.yaml").write_text(yaml.safe_dump(rel.spec(dest, classes)))
    return rel.fingerprint(manifest), dict(counts=counts, classes=classes, added=8, removed=0, modified=0, splitBasis="合成图按位置划分，无现场数据")
