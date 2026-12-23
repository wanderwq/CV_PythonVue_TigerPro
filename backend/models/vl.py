"""Isolated Qwen-VL catalog overrides and private frame reviews."""

from datetime import datetime
from typing import ClassVar

from sqlalchemy.dialects.mysql import MEDIUMBLOB

from extensions import db


class VLConfig(db.Model):
    __tablename__ = "vl_config"
    key = db.Column(db.String(64), primary_key=True)
    revision = db.Column(db.Integer, nullable=False)
    value = db.Column(db.JSON, nullable=False)
    __mapper_args__: ClassVar = {"version_id_col": revision}


class VLRecord(db.Model):
    __tablename__ = "vl_record"
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.Integer, nullable=False, index=True)
    org = db.Column(db.Integer, index=True)
    created = db.Column(db.DateTime, default=datetime.now, nullable=False)
    source = db.Column(db.String(12), nullable=False)
    name = db.Column(db.String(180), nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON, nullable=False)
    reviews = db.Column(db.JSON, nullable=False, default=dict)
    image = db.deferred(
        db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=False)
    )
    revision = db.Column(db.Integer, nullable=False)
    __mapper_args__: ClassVar = {"version_id_col": revision}


class OpenVLRecord(db.Model):
    """One durable reservation per credential and submission, including failures."""

    __tablename__ = "open_vl_record"
    __table_args__ = (db.UniqueConstraint("owner", "submission_id"),)
    id = db.Column(db.Integer, primary_key=True)
    owner = db.Column(db.String(68), nullable=False)
    submission_id = db.Column(db.String(32), nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    created = db.Column(db.DateTime, default=datetime.now, nullable=False)
    state = db.Column(db.String(12), nullable=False, default="pending")
    snapshot = db.Column(db.JSON, nullable=False)
    result = db.Column(db.JSON, nullable=False, default=dict)
    reviews = db.Column(db.JSON, nullable=False, default=dict)
    image = db.deferred(
        db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=False)
    )
    revision = db.Column(db.Integer, nullable=False)
    __mapper_args__: ClassVar = {"version_id_col": revision}
