"""Durable scheduling for the shared single-host project build volume."""
import fcntl
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from flask import current_app
from sqlalchemy.orm import Session
from sqlalchemy import func
from extensions import db
from models.project import BuildRun


class Lease(db.Model):
    __tablename__='v5_build_lease'
    run=db.Column(db.Integer,primary_key=True)
    org=db.Column(db.Integer,nullable=False,index=True)
    token=db.Column(db.String(32),nullable=False)
    attempt=db.Column(db.Integer,nullable=False)
    started=db.Column(db.BigInteger,nullable=False)
    expires=db.Column(db.BigInteger,nullable=False)


@contextmanager
def lock(name):
    root=Path(current_app.instance_path)/'scheduler'
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (root/name).open('a') as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def recover(now):
    active=BuildRun.query.filter(BuildRun.state.in_(('training','evaluating','compiling'))).all()
    for run in active:
        lease=db.session.get(Lease,run.id)
        if lease and lease.expires>now:
            continue
        # An expired heartbeat is NOT sufficient proof of process termination.
        with lock('org-'+str(run.org)) as free:
            if free:
                run.state='compile_failed' if run.evidence.get('release') else 'failed'
                run.error='工作进程中断，已保留最后可用断点，请核对后重试'
                run.command=''
                if lease:
                    lease.expires=0
    db.session.commit()


def candidates():
    q=db.session.query(BuildRun.org,func.min(BuildRun.id).label('first')).filter_by(state='queued').group_by(BuildRun.org).subquery()
    last=db.session.query(Lease.org,func.max(Lease.started).label('stamp')).group_by(Lease.org).subquery()
    return db.session.query(q.c.org,q.c.first).outerjoin(last,last.c.org==q.c.org).order_by(
        func.coalesce(last.c.stamp,0),q.c.first).all()


def renew(engine,rid,token,stop):
    while not stop.wait(15):
        try:
            with Session(engine) as s:
                changed=s.query(Lease).filter_by(run=rid,token=token).update(dict(expires=int(time.time())+90))
                s.commit()
                if not changed:
                    return
        except Exception:
            # The process lock still excludes another owner. Retry on the next tick.
            continue


@contextmanager
def claim():
    from contextlib import ExitStack
    with ExitStack() as held:
        selected=None
        with lock('admission') as admitted:
            if admitted:
                recover(int(time.time()))
                for org,rid in candidates():
                    if not held.enter_context(lock('org-'+str(org))):
                        continue
                    task=db.session.get(BuildRun,rid)
                    if task.plan.get('device')=='gpu' and not held.enter_context(lock('gpu')):
                        continue
                    if not BuildRun.query.filter_by(id=rid,state='queued').update({'state':'training'}):
                        continue
                    lease=db.session.get(Lease,rid)
                    if not lease:
                        lease=Lease(org=org,run=rid,attempt=0)
                        db.session.add(lease)
                    lease.attempt+=1
                    token=lease.token=os.urandom(16).hex()
                    lease.started=time.time_ns()
                    lease.expires=int(time.time())+90
                    task.evidence=dict(task.evidence or {},attempt=lease.attempt)
                    selected=rid
                    db.session.commit()
                    break
        if selected is None:
            db.session.rollback()
            yield None
            return
        stop=threading.Event()
        t=threading.Thread(target=renew,args=(db.engine,selected,token,stop),daemon=True)
        t.start()
        try:
            yield db.session.get(BuildRun,selected)
        finally:
            stop.set()
            t.join(timeout=2)
            db.session.rollback()
            Lease.query.filter_by(run=selected,token=token).update(dict(expires=0))
            db.session.commit()
