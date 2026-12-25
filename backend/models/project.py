"""Additive tables only. Legacy assets are never assigned to projects implicitly."""

from datetime import datetime

from extensions import db


class Project(db.Model):
    __tablename__ = "ai_project"
    id = db.Column(db.Integer, primary_key=True)
    owner_ref = db.Column(db.String(80), nullable=True)
    name = db.Column(db.String(100), nullable=False)
    owner = db.Column(db.Integer, nullable=False)
    members = db.Column(db.JSON, nullable=False, default=list)
    org = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.utcnow)


class Release(db.Model):
    __tablename__ = "ai_asset_release"
    id = db.Column(db.Integer, primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    kind = db.Column(db.String(16), nullable=False)
    family = db.Column(db.String(100), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    parent = db.Column(db.Integer)
    source = db.Column(db.Integer)
    digest = db.Column(db.String(64), nullable=False)
    folder = db.Column(db.String(40), nullable=False)
    info = db.Column(db.JSON, nullable=False)
    author = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (
        db.UniqueConstraint("project", "kind", "family", "version"),
        db.UniqueConstraint("project", "kind", "family", "digest"),
    )


class Grant(db.Model):
    __tablename__ = "ai_release_grant"
    id = db.Column(db.Integer, primary_key=True)
    asset = db.Column(db.Integer, nullable=False, index=True)
    issuer = db.Column(db.Integer, nullable=False)
    target = db.Column(db.Integer, nullable=False, index=True)
    parent = db.Column(db.Integer)
    rights = db.Column(db.JSON, nullable=False)
    expires = db.Column(db.DateTime, nullable=False)
    revoked = db.Column(db.Boolean, default=False)
    author = db.Column(db.Integer)


class Activity(db.Model):
    __tablename__ = "ai_project_activity"
    id = db.Column(db.Integer, primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    action = db.Column(db.String(32), nullable=False)
    author = db.Column(db.Integer, nullable=False)
    asset = db.Column(db.Integer, index=True)
    info = db.Column(db.JSON, nullable=False, default=dict)
    created = db.Column(db.DateTime, default=datetime.utcnow)


class Binding(db.Model):
    __tablename__ = "ai_camera_binding"
    id = db.Column(db.Integer, primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    pipeline = db.Column(db.Integer, nullable=False)
    camera = db.Column(db.Integer, nullable=False)
    active = db.Column(db.JSON)
    previous = db.Column(db.JSON)
    candidate = db.Column(db.JSON)
    __table_args__ = (db.UniqueConstraint("pipeline", "camera"),)


class ResourceDelivery(db.Model):
    __tablename__ = "p3_resource_delivery"
    id = db.Column(db.Integer, primary_key=True)
    customer = db.Column(db.Integer, nullable=False)
    target = db.Column(db.Integer, nullable=False, index=True)
    issuer = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(12), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    content = db.Column(db.JSON, nullable=False)
    grant_id = db.Column(db.Integer, unique=True)
    rights = db.Column(db.JSON, nullable=False)
    expires = db.Column(db.DateTime, nullable=False)
    revoked = db.Column(db.Boolean, default=False, nullable=False)
    created = db.Column(db.DateTime, default=datetime.utcnow)


class ImportReview(db.Model):
    __tablename__ = "p3_import_review"
    id = db.Column(db.Integer, primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    author = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    blob = db.Column(db.String(64), nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    report = db.Column(db.JSON, nullable=False)
    status = db.Column(db.String(20), nullable=False)
    reviewer = db.Column(db.Integer)
    note = db.Column(db.String(400))
    asset = db.Column(db.Integer)
    created = db.Column(db.DateTime, default=datetime.utcnow)
    decided = db.Column(db.DateTime)


class BuildRun(db.Model):
    """Isolated project queue. Never submitted to legacy GPU workers."""
    __tablename__ = "p4_build_run"
    id = db.Column(db.Integer, primary_key=True)
    org = db.Column(db.Integer, nullable=False, index=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    author = db.Column(db.Integer, nullable=False)
    state = db.Column(db.String(24), nullable=False, default="queued")
    command = db.Column(db.String(16), default="")
    plan = db.Column(db.JSON, nullable=False)
    evidence = db.Column(db.JSON, nullable=False, default=dict)
    epoch = db.Column(db.Integer, default=0)
    error = db.Column(db.String(200), default="")
    created = db.Column(db.DateTime, default=datetime.utcnow)
    updated = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AppPublication(db.Model):
    """An immutable delivery manifest, distinct from an editable EVA draft."""
    __tablename__ = "p5_publication"
    id = db.Column(db.Integer, primary_key=True)
    org = db.Column(db.Integer, nullable=False)
    project = db.Column(db.Integer, nullable=False, index=True)
    pipeline = db.Column(db.Integer, nullable=False)
    revision = db.Column(db.Integer, nullable=False, unique=True)
    version = db.Column(db.Integer, nullable=False)
    manifest = db.Column(db.JSON, nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    author = db.Column(db.Integer, nullable=False)
    created = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("pipeline", "version"),)


class FleetNode(db.Model):
    __tablename__ = "p6_node"
    id = db.Column(db.String(32), primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    org = db.Column(db.Integer, nullable=False)
    seq = db.Column(db.Integer, default=0)
    seen = db.Column(db.Integer, default=0)
    status = db.Column(db.JSON, default=dict)
    pending = db.Column(db.String(32))


class FleetJob(db.Model):
    __tablename__ = "p6_job"
    id = db.Column(db.String(32), primary_key=True)
    project = db.Column(db.Integer, nullable=False, index=True)
    device = db.Column(db.String(32), nullable=False)
    author = db.Column(db.Integer, nullable=False)
    op = db.Column(db.String(32), nullable=False)
    seq = db.Column(db.Integer, nullable=False)
    created = db.Column(db.Integer, nullable=False)
    due = db.Column(db.Integer, nullable=False)
    state = db.Column(db.String(16), nullable=False)
    detail = db.Column(db.JSON, nullable=False)
    reason = db.Column(db.String(160), default="")


class DeviceClaim(db.Model):
    __tablename__ = "v46_device_claim"
    id = db.Column(db.String(32), primary_key=True)
    proof = db.Column(db.String(64), index=True)
    seq = db.Column(db.Integer, nullable=False)
    expiry = db.Column(db.Integer, nullable=False)
    frozen = db.Column(db.Boolean, nullable=False, default=False)
    org = db.Column(db.Integer)
    project = db.Column(db.Integer)
    info = db.Column(db.JSON, default=dict)


class ControlRecord(db.Model):
    __tablename__ = "v46_controls"
    id = db.Column(db.Integer, primary_key=True)
    org = db.Column(db.Integer, nullable=False, index=True)
    project = db.Column(db.Integer, nullable=False, default=0)
    actor = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(40), nullable=False)
    subject = db.Column(db.String(120), nullable=False)
    data = db.Column(db.JSON, nullable=False)
    created = db.Column(db.DateTime, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint("org","project","kind","subject"),)
