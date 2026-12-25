"""Marker shared by resources whose access follows one verified work identity."""
from extensions import db


class OrgAsset:
    in_catalog = False  # Only explicitly published models override this predicate.
    work_org = db.Column(db.Integer, nullable=True, index=True)
