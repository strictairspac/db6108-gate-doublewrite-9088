from time import time

from fastapi import HTTPException
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import IntegrityError

from src.models.backups import backup_segments
from src.models.journal import journal
from src.services.journal import SEAL_LOCK_KEY
from src.utils.serial import content_digest
from . import audit


def segment_digest(rows):
    return content_digest({
        "first": rows[0]["seq"], "last": rows[-1]["seq"],
        "rows": [[row["seq"], row["row_digest"]] for row in rows],
    })


def pending_count(db):
    sealed = db.scalar(select(func.max(backup_segments.c.last_seq))) or 0
    return db.scalar(select(func.count()).select_from(journal).where(journal.c.seq > sealed))


def list_segments(db):
    segments = [dict(row) for row in db.execute(select(backup_segments).order_by(backup_segments.c.id)).mappings()]
    span = db.execute(select(func.min(journal.c.at), func.max(journal.c.at), func.count())).one()
    return {
        "segments": segments,
        "journal": {"entries": span[2], "pending": pending_count(db), "first_at": span[0], "last_at": span[1]},
    }


def seal(db, actor):
    """Archive committed journal rows into a new chained segment.

    The seal is consistent with concurrent commits: on MySQL the locking read
    is a current read whose next-key locks wait out in-flight transactions; on
    PostgreSQL the exclusive advisory lock does the same against the shared
    locks taken by journal appends. A change committed concurrently is either
    inside this segment or the next, never lost in between. Live registration
    and signing keep working throughout; the journal is append-only, so
    sealing never locks the business tables.
    """
    if db.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SEAL_LOCK_KEY})
    last = db.execute(select(backup_segments).order_by(backup_segments.c.id.desc()).limit(1)).mappings().first()
    first_seq = 1 if last is None else last["last_seq"] + 1
    rows = [dict(row) for row in db.execute(
        select(journal).where(journal.c.seq >= first_seq).order_by(journal.c.seq).with_for_update()
    ).mappings()]
    if not rows:
        raise HTTPException(409, "没有新的变更可以封存")
    try:
        change = db.execute(insert(backup_segments).values(
            first_seq=rows[0]["seq"], last_seq=rows[-1]["seq"], entries=len(rows),
            digest=segment_digest(rows), previous=last["digest"] if last else "0" * 64,
            sealed_at=int(time()), sealed_by=actor,
        ))
    except IntegrityError as exc:
        raise HTTPException(409, "另一个封存操作正在写入，请稍后重试") from exc
    segment_id = change.inserted_primary_key[0]
    audit.record(db, "seal_backup", actor, "segment", segment_id)
    return dict(db.execute(select(backup_segments).where(backup_segments.c.id == segment_id)).mappings().first())
