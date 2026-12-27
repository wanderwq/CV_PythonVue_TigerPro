"""Per-sample YOLO diagnostics used by the draft editor and the training gate."""
from math import isfinite


def check_labels(path, classes):
    if not path or not path.is_file():
        return "error", "缺少标注文件，请补画目标或保存为空白负样本", 0
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError):
        return "error", "标签无法读取，请使用 UTF-8 文本或重新标注", 0
    if not text:
        return "warning", "空标注，请核对是否为无目标的负样本", 0
    count = 0
    seen = set()
    issues = []
    for n, line in enumerate(text.splitlines(), 1):
        parts = line.split()
        reason = None
        if len(parts) != 5:
            reason = "检测标签应包含类别、中心坐标和宽高共 5 列"
        elif not parts[0].isascii() or not parts[0].isdigit() or len(parts[0]) > 8 or (
                classes and int(parts[0]) >= len(classes)):
            reason = "类别编号不在数据集类别表内"
        else:
            try:
                x, y, w, h = map(float, parts[1:])
                if not all(map(isfinite, (x, y, w, h))) or not 0 < w <= 1 or not 0 < h <= 1:
                    reason = "框宽高应大于 0 且不超过 1，坐标应为有限数值"
                elif not (w/2 - 1e-5 <= x <= 1 - w/2 + 1e-5 and h/2 - 1e-5 <= y <= 1 - h/2 + 1e-5):
                    reason = "框越过图像边界，请缩小或移动框"
                else:
                    seen.add((int(parts[0]), x, y, w, h))
                    count += 1
            except ValueError:
                reason = "框坐标须为数字"
        if reason and len(issues) < 3:
            issues.append(f"第 {n} 行：{reason}")
    if issues:
        return "error", "、".join(issues), count
    if count > len(seen):
        return "warning", "同一目标框重复，请删除多余的框", count
    return "", "", count


def inspect_release(asset):
    from PIL import Image
    from services import releases as rel
    folder = rel.verify(asset).parent
    issues, images, boxes, train_boxes = [], 0, 0, 0
    for split in ("train", "val", "test"):
        for image in sorted((folder / "images" / split).glob("*")):
            if not image.is_file() or image.suffix.lower() not in rel.IMG_EXTENSIONS:
                continue
            images += 1
            label = folder / "labels" / split / (image.stem + ".txt")
            level, reason, count = check_labels(label, asset.info["classes"])
            boxes += count
            if split == "train":
                train_boxes += count
            try:
                with Image.open(image) as im:
                    im.verify()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                level, reason = "error", "图片损坏或尺寸异常，请更换原图"
            if reason:
                issues.append(dict(level=level, name=split+"/"+image.name, reason=reason,
                                   stem=image.stem if split != "test" else None))
    if not train_boxes:
        issues.insert(0, dict(level="error", name="训练集", reason="训练集没有有效目标框，请补充正样本"))
    return dict(images=images, boxes=boxes, errors=sum(i["level"] == "error" for i in issues),
                total=len(issues), files=issues)
