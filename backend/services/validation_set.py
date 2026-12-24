"""Read only the val manifest, in the same order for preview and scoring."""
import hashlib
import json
from pathlib import Path

from services import releases as rel


class ValidationSet:
    def __init__(self, asset):
        self.folder = rel.root(asset).resolve()
        if rel.storage() not in self.folder.parents:
            raise ValueError("数据版本目录异常")
        manifest = json.loads((self.folder / "manifest.json").read_text())
        if rel.fingerprint(manifest) != asset.digest:
            raise ValueError("数据版本清单校验失败")
        self.files = manifest["files"]
        self.classes = manifest["classes"]
        self.keys = sorted(
            key for key in self.files
            if Path(key).parent == Path("images/val") and Path(key).suffix.lower() in rel.IMG_EXTENSIONS
        )

    def _read(self, key, limit):
        path = self.folder / key
        if key not in self.files or path.resolve() != path or not path.is_file():
            raise ValueError("验证图或标注缺失、路径异常")
        if path.stat().st_size > limit:
            raise ValueError("验证文件过大（图像上限 12 MB、标注上限 2 MB）")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.files[key]:
            raise ValueError("验证图或标注与固定版本不一致")
        return raw

    def image(self, position):
        if not 1 <= position <= len(self.keys):
            raise ValueError("验证图序号超出范围")
        key = self.keys[position - 1]
        return self._read(key, 12 * 1024**2), Path(key)

    def labels(self, image, width, height):
        raw = self._read(f"labels/val/{image.stem}.txt", 2 * 1024**2)
        boxes = []
        for line in raw.decode("utf-8-sig").strip().splitlines():
            cid, *coords = line.split()
            x, y, w, h = map(float, coords)
            if not (cid.isdigit() and 0 <= int(cid) < len(self.classes)
                    and 0 < w <= 1 and 0 < h <= 1 and w/2 - 1e-5 <= x <= 1 - w/2 + 1e-5
                    and h/2 - 1e-5 <= y <= 1 - h/2 + 1e-5):
                raise ValueError("检测标注无效，请核对类别与坐标")
            boxes.append(dict(classId=int(cid), bbox=[(x-w/2)*width, (y-h/2)*height,
                                                      (x+w/2)*width, (y+h/2)*height]))
        return boxes
