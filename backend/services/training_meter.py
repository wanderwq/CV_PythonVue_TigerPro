"""V4 GPU time starts only when a trainer reports its device."""
import time
from sqlalchemy.orm import Session
from sqlalchemy import func
from flask import current_app
from extensions import db
from models.training import TrainingUsage

MS_PER_HOUR = 3_600_000


def total_ms(session, org):
    return session.query(func.sum(TrainingUsage.cards * TrainingUsage.milliseconds)).filter_by(org=org).scalar() or 0


class TrainingMeter:
    def __init__(self, job):
        self.enabled = current_app.config.get("EDGE_V4_PREVIEW", False) or current_app.config.get("TRAINING_METER_ENABLED", False)
        self.org, self.job = job.work_org, job.id
        self.owner = job.owner_ref
        self.attempt = None
        self.last = 0

    def start(self, device, cards=1):
        if not self.enabled or self.attempt is not None:
            return
        from services.customer_limits import entitlement, LimitError
        actor = (self.owner or "").removeprefix("user:")
        if not self.org or not actor.isdecimal() or int(actor) <= 0:
            raise LimitError("无法核实训练任务的客户或创建人")
        limits = entitlement(self.org, int(actor))
        if str(device).split(":")[0] != "cuda":
            return
        if type(cards) is not int or cards < 1:
            raise LimitError("无法核实 GPU 数量")
        self.budget = limits["Hours"] * MS_PER_HOUR
        with Session(db.engine) as session:
            if 0 <= self.budget <= total_ms(session, self.org):
                raise LimitError("客户 GPU 卡时已用尽")
            row = TrainingUsage(org=self.org, job=self.job, cards=cards)
            session.add(row)
            session.flush()
            attempt = row.id
            session.commit()
            self.attempt = attempt
        self.started = time.monotonic_ns()

    def tick(self, final=False):
        if self.attempt is None:
            return
        elapsed = (time.monotonic_ns() - self.started) // 1_000_000
        if not final and elapsed - self.last < 5000:
            return
        with Session(db.engine) as session:
            row = session.get(TrainingUsage, self.attempt)
            if self.budget >= 0:
                other=total_ms(session,self.org)-row.cards*row.milliseconds
                elapsed=min(elapsed,max(0,(self.budget-other)//row.cards))
            row.milliseconds = max(row.milliseconds, elapsed)
            row.closed = final
            session.commit()
            self.last = elapsed
            if final:
                self.attempt = None
            elif self.budget>=0 and self.budget-total_ms(session,self.org)<row.cards:
                raise RuntimeError("客户 GPU 卡时已用尽，训练已停止")
