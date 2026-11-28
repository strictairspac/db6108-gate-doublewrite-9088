from time import time

from fastapi import HTTPException
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from src.constants.job_state import JobState
from src.models.cases import cases
from src.models.reviews import reviews
from . import audit, journal, runs


def get(db, run_id):
    row = db.execute(select(reviews).where(reviews.c.run_id == run_id)).mappings().first()
    return dict(row) if row else None


def sign(db, run_id, data, actor):
    run = runs.get(db, run_id)
    if run["status"] != JobState.DONE:
        raise HTTPException(409, "批次执行成功后才能签核")
    created_at = int(time())
    try:
        db.execute(insert(reviews).values(run_id=run_id, note=data.note, actor=actor, created_at=created_at))
    except IntegrityError as exc:
        raise HTTPException(409, "该批次已经签核") from exc
    case_row = db.execute(select(cases).where(cases.c.id == run["case_id"])).mappings().first()
    review_row = {"run_id": run_id, "actor": actor, "note": data.note, "created_at": created_at}
    core, evidence = journal.review_evidence(case_row, run, review_row)
    journal.append(db, "review", run_id, "upsert", {**core, "evidence": evidence})
    audit.record(db, "review", actor, "run", run_id)
    return get(db, run_id)
