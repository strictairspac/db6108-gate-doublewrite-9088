from time import time

from sqlalchemy import insert, select, text

from src.models.cases import cases
from src.models.journal import journal
from src.models.reviews import reviews
from src.models.runs import runs
from src.utils.serial import content_digest

# Sealing takes the matching exclusive lock on PostgreSQL, so an in-flight
# commit is either inside the segment being sealed or the next one. MySQL gets
# the same guarantee from the sealing read's next-key locks.
SEAL_LOCK_KEY = 86420801

CASE_KEYS = ("id", "code", "title", "description", "payload", "created_by")
RUN_KEYS = ("id", "case_id", "status", "parameter", "actor", "created_at", "finished_at", "result", "failure", "digest")
REVIEW_KEYS = ("run_id", "actor", "note", "created_at")


def case_snapshot(row):
    return {key: row[key] for key in CASE_KEYS}


def run_snapshot(row):
    return {key: row[key] for key in RUN_KEYS}


def review_evidence(case_row, run_row, review_row):
    core = {key: review_row[key] for key in REVIEW_KEYS}
    return core, {
        "case_id": case_row["id"],
        "run_id": run_row["id"],
        "case_digest": content_digest(case_snapshot(case_row)),
        "run_digest": content_digest(run_snapshot(run_row)),
        "review_digest": content_digest(core),
    }


def fingerprint(entity, entity_id, op, payload):
    return content_digest({"entity": entity, "entity_id": entity_id, "op": op, "payload": payload})


def append(db, entity, entity_id, op, payload, at=None):
    if db.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": SEAL_LOCK_KEY})
    db.execute(insert(journal).values(
        at=int(at if at is not None else time()),
        entity=entity, entity_id=entity_id, op=op, payload=payload,
        row_digest=fingerprint(entity, entity_id, op, payload),
    ))


def baseline(db):
    """Journal pre-existing rows once, so upgrades keep a recoverable base."""
    at = int(time())
    journaled = {
        (row.entity, row.entity_id)
        for row in db.execute(select(journal.c.entity, journal.c.entity_id).distinct())
    }
    added = 0
    for row in db.execute(select(cases)).mappings():
        if ("case", row["id"]) not in journaled:
            append(db, "case", row["id"], "upsert", case_snapshot(row), at=at)
            added += 1
    for row in db.execute(select(runs)).mappings():
        if ("run", row["id"]) not in journaled:
            append(db, "run", row["id"], "upsert", run_snapshot(row), at=at)
            added += 1
    for row in db.execute(select(reviews)).mappings():
        if ("review", row["run_id"]) not in journaled:
            case_row = db.execute(select(cases).join(runs, runs.c.case_id == cases.c.id).where(runs.c.id == row["run_id"])).mappings().first()
            run_row = db.execute(select(runs).where(runs.c.id == row["run_id"])).mappings().first()
            if case_row is None or run_row is None:
                continue
            core, evidence = review_evidence(case_row, run_row, row)
            append(db, "review", row["run_id"], "upsert", {**core, "evidence": evidence}, at=at)
            added += 1
    return added
