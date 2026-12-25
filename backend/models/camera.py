"""摄像头实体（table: camera）。

存放虚拟/网络摄像头元信息：本地视频(ffmpeg 模拟)或 rtsp 网络源。
"""
from datetime import datetime

from extensions import db
from models.org_asset import OrgAsset


class Camera(OrgAsset, db.Model):
    __tablename__ = "camera"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)              # 摄像头名称
    source_type = db.Column(db.String(16), default="file")       # file / rtsp
    source = db.Column(db.String(500))                            # 本地相对路径 或 rtsp:// URL
    location = db.Column(db.String(128))                          # 位置/备注
    resolution = db.Column(db.Integer, default=640)              # 输出宽(px)
    fps = db.Column(db.Integer, default=15)                      # 输出帧率
    status = db.Column(db.String(1), default="0")               # 0启用 1停用
    create_time = db.Column(db.DateTime, default=datetime.utcnow)
    update_time = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "sourceType": self.source_type,
            # Network addresses may contain both passwords and query credentials.
            "source": "" if self.source_type == "rtsp" else self.source,
            "sourceConfigured": bool(self.source),
            "location": self.location,
            "resolution": self.resolution,
            "fps": self.fps,
            "status": self.status,
            "createTime": self.create_time.isoformat() if self.create_time else None,
            "updateTime": self.update_time.isoformat() if self.update_time else None,
        }


class CameraGrouping(db.Model):
    __tablename__ = "camera_grouping"
    camera_id = db.Column(db.Integer, primary_key=True)
    path = db.Column(db.String(128), nullable=False)


class CameraWallPlan(db.Model):
    __tablename__ = "camera_wall_plan"
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, nullable=False, index=True)
    org = db.Column(db.Integer, index=True)
    project = db.Column(db.Integer, index=True)
    name = db.Column(db.String(64), nullable=False)
    config = db.Column(db.JSON, nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": revision}
