"""Marker shared by resources whose access follows one verified work identity."""
from extensions import db


class OrgAsset:
    work_org = db.Column(db.Integer, nullable=True, index=True)
