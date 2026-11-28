from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, func, insert, select

from src.constants.job_state import JobState
from src.domain import scenario
from src.models.cases import cases
from src.models.reviews import reviews
from src.models.runs import runs
from . import audit, journal


def get(db, case_id):
    entry = db.execute(select(cases).where(cases.c.id == case_id)).mappings().first()
    if entry is None:
        raise HTTPException(404, "资料不存在")
    return dict(entry)


def list_entries(db):
    return [dict(row) for row in db.execute(select(cases).order_by(cases.c.id.desc()).limit(100)).mappings()]


def create(db, data, actor):
    validator = getattr(scenario, "validate", None)
    if validator is not None:
        try:
            validator(data.payload)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    change = db.execute(insert(cases).values(**data.model_dump(), code=f"CASE-{uuid4().hex[:12].upper()}", created_by=actor))
    case_id = change.inserted_primary_key[0]
    entry = get(db, case_id)
    journal.append(db, "case", case_id, "upsert", journal.case_snapshot(entry))
    audit.record(db, "create_case", actor, "case", case_id)
    return entry


def remove(db, case_id, actor):
    entry = get(db, case_id)
    queued = db.scalar(
        select(func.count()).select_from(runs).where(runs.c.case_id == case_id, runs.c.status == JobState.QUEUED)
    )
    if queued:
        raise HTTPException(409, "该资料还有等待执行的批次，不能删除")
    for run in db.execute(select(runs).where(runs.c.case_id == case_id)).mappings():
        if db.scalar(select(reviews.c.run_id).where(reviews.c.run_id == run["id"])) is not None:
            db.execute(delete(reviews).where(reviews.c.run_id == run["id"]))
            journal.append(db, "review", run["id"], "delete", None)
        db.execute(delete(runs).where(runs.c.id == run["id"]))
        journal.append(db, "run", run["id"], "delete", None)
    db.execute(delete(cases).where(cases.c.id == entry["id"]))
    journal.append(db, "case", entry["id"], "delete", None)
    audit.record(db, "delete_case", actor, "case", case_id)
