"""Per-dataset review notes, separate from raw images, YOLO labels and splits."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


class ReviewConflict(Exception):
    pass


def _file(root: Path):
    return root / ".annotation-reviews.sqlite3"


def _digest(image):
    with image.open("rb") as f:
        h = hashlib.sha256()
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
        return h.hexdigest()


def attach_reviews(root, samples):
    path = _file(root)
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        rows = {s: (sha, data) for s, sha, data in conn.execute(
            "SELECT stem, image_sha, data FROM reviews")}
    for sample in samples:
        stem = sample["stem"]
        if stem not in rows:
            continue
        sha, data = rows[stem]
        image = root / "raw" / "images" / sample["split"] / Path(sample["name"]).name
        if image.is_file() and sha == _digest(image):
            sample["review"] = json.loads(data)


def save_review(root, stem, image, body):
    """Write one marker. A stale browser must never replace another review."""
    if not isinstance(body, dict) or type(body.get("version")) is not int:
        raise ValueError("缺少复核版本")
    if type(body.get("priority")) is not bool or type(body.get("resolved")) is not bool:
        raise ValueError("无效的复核状态")
    review = {"priority": body["priority"], "resolved": body["resolved"]}
    for key, limit in (("reason", 500), ("suggestion", 500), ("note", 500)):
        value = body.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError("复核内容每项最多 500 字")
        review[key] = value.strip()
    if not review["reason"] or (not body["version"] and review["resolved"]):
        raise ValueError("请先填写存疑原因并标记存疑")
    sha = _digest(image)
    with closing(sqlite3.connect(_file(root))) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS reviews (
            stem TEXT PRIMARY KEY, image_sha TEXT NOT NULL, data TEXT NOT NULL)""")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT image_sha, data FROM reviews WHERE stem=?", (stem,)).fetchone()
        previous = json.loads(row[1]) if row and row[0] == sha else {}
        version = previous.get("version", 0)
        if version != body["version"]:
            raise ReviewConflict("复核记录已变化，请刷新后重新确认")
        review["version"] = version + 1
        review["updatedAt"] = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT OR REPLACE INTO reviews VALUES (?, ?, ?)",
                     (stem, sha, json.dumps(review, ensure_ascii=False)))
    return review
