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


def _belt_rule(conn):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='belt_rules'").fetchone():
        row = conn.execute("SELECT version, percent FROM belt_rules ORDER BY version DESC LIMIT 1").fetchone()
        if row:
            return dict(version=row[0], percent=row[1])
    return dict(version=0, percent=30)


def save_belt_rule(root, body):
    """Only an explicitly staged coal review draft has belt geometry. Never change labels."""
    if not (root / ".coal-review.json").is_file() or not _file(root).is_file():
        raise ValueError("当前草稿未配置皮带复核")
    if not isinstance(body, dict) or type(body.get("version")) is not int:
        raise ValueError("缺少规则版本")
    percent = body.get("percent")
    if type(percent) is not int or not 1 <= percent <= 100:
        raise ValueError("占比必须是 1 至 100 的整数")
    with closing(sqlite3.connect(_file(root))) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = _belt_rule(conn)
        if previous["version"] != body["version"]:
            raise ReviewConflict("占比已由其他人修改，请刷新后再试")
        if previous["percent"] == percent:
            return previous
        conn.execute("""CREATE TABLE IF NOT EXISTS belt_rules (
            version INTEGER PRIMARY KEY, percent INTEGER NOT NULL, updated_at TEXT NOT NULL)""")
        version = previous["version"] + 1
        conn.execute("INSERT INTO belt_rules VALUES (?, ?, ?)",
                     (version, percent, datetime.now(timezone.utc).isoformat()))
        return dict(version=version, percent=percent)


def attach_reviews(root, samples):
    path = _file(root)
    if not path.is_file():
        return
    geometry = root / ".coal-review.json"
    belts = json.loads(geometry.read_text(encoding="utf-8")) if geometry.is_file() else {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        rule = _belt_rule(conn) if belts else None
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
            if sha in belts:
                sample["belt"] = belts[sha]
    return rule


def save_review(root, stem, image, body, reviewer=None):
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
        if (root / ".coal-review.json").is_file():
            rule = _belt_rule(conn)
            if review["resolved"] and body.get("beltVersion") != rule["version"]:
                raise ReviewConflict("占比已变化，请刷新后按新比例复核")
            review["beltPercent"] = rule["percent"]
        if reviewer:
            review["reviewer"] = reviewer
        review["version"] = version + 1
        review["updatedAt"] = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT OR REPLACE INTO reviews VALUES (?, ?, ?)",
                     (stem, sha, json.dumps(review, ensure_ascii=False)))
    return review
