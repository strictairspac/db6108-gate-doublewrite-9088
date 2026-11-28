import logging
from time import time

from fastapi import HTTPException
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from src.config.resources import engine
from src.constants.recovery_state import RecoveryState
from src.models.backups import backup_segments
from src.models.journal import journal
from src.models.recovery import drill_entries, drill_publication, recovery_jobs
from src.utils.serial import content_digest
from . import audit, backups, journal as journal_service

logger = logging.getLogger(__name__)

BATCH = 100


def get(db, job_id):
    job = db.execute(select(recovery_jobs).where(recovery_jobs.c.id == job_id)).mappings().first()
    if job is None:
        raise HTTPException(404, "恢复任务不存在")
    return dict(job)


def list_jobs(db):
    statement = select(recovery_jobs).order_by(recovery_jobs.c.id.desc()).limit(100)
    return [dict(row) for row in db.execute(statement).mappings()]


def create_job(db, data, actor):
    now = int(time())
    if data.target_at > now:
        raise HTTPException(422, "恢复时点不能晚于当前时间")
    target_seq = db.scalar(select(func.max(journal.c.seq)).where(journal.c.at <= data.target_at)) or 0
    if target_seq == 0:
        raise HTTPException(422, "所选时点之前没有已落库的变更，无法恢复")
    sealed = db.scalar(select(func.max(backup_segments.c.last_seq))) or 0
    if target_seq > sealed:
        raise HTTPException(422, "所选时点超出已封存的备份范围，请先封存备份段")
    change = db.execute(insert(recovery_jobs).values(
        target_at=data.target_at, target_seq=target_seq, status=RecoveryState.QUEUED,
        progress_seq=0, simulate=data.simulate, actor=actor, created_at=now,
    ))
    job_id = change.inserted_primary_key[0]
    audit.record(db, "recover_start", actor, "recovery", job_id)
    return get(db, job_id)


class RecoveryFailure(Exception):
    def __init__(self, job_id, cause):
        super().__init__(str(cause))
        self.job_id = job_id
        self.cause = cause


def fail(failure):
    with engine.begin() as db:
        statement = select(recovery_jobs.c.status).where(recovery_jobs.c.id == failure.job_id).with_for_update()
        if db.scalar(statement) not in (RecoveryState.QUEUED, RecoveryState.APPLYING):
            return
        db.execute(update(recovery_jobs).where(recovery_jobs.c.id == failure.job_id).values(
            status=RecoveryState.FAILED, failure="恢复执行中断，请检查 worker 日志", finished_at=int(time()),
        ))
        audit.record(db, "recover_fail", "worker", "recovery", failure.job_id)


def service_one():
    """Apply one batch of one recovery job; resume interrupted jobs in place."""
    with engine.begin() as db:
        statement = (
            select(recovery_jobs)
            .where(recovery_jobs.c.status.in_([RecoveryState.QUEUED, RecoveryState.APPLYING]))
            .order_by(recovery_jobs.c.id).limit(1).with_for_update(skip_locked=True)
        )
        job = db.execute(statement).mappings().first()
        if job is None:
            return False
        try:
            step(db, dict(job))
        except SQLAlchemyError:
            raise  # Transient: the next worker pass resumes the same target.
        except Exception as exc:
            raise RecoveryFailure(job["id"], exc) from exc
        return True


def step(db, job):
    if job["status"] == RecoveryState.QUEUED:
        db.execute(update(recovery_jobs).where(recovery_jobs.c.id == job["id"]).values(status=RecoveryState.APPLYING))
    rows = db.execute(
        select(journal).where(journal.c.seq > job["progress_seq"], journal.c.seq <= job["target_seq"])
        .order_by(journal.c.seq).limit(BATCH)
    ).mappings().all()
    progress = job["progress_seq"]
    for row in rows:
        apply_entry(db, job, row)
        progress = row["seq"]
    if progress != job["progress_seq"]:
        db.execute(update(recovery_jobs).where(recovery_jobs.c.id == job["id"]).values(progress_seq=progress))
    if progress >= job["target_seq"]:
        finish_job(db, job)


def apply_entry(db, job, row):
    key = [drill_entries.c.job_id == job["id"], drill_entries.c.entity == row["entity"],
           drill_entries.c.entity_id == row["entity_id"]]
    if row["op"] == "delete":
        db.execute(delete(drill_entries).where(*key))
        return
    payload = row["payload"]
    if job["simulate"] == "fingerprint_mismatch":
        payload = tampered(row["entity"], payload)
    digest = journal_service.fingerprint(row["entity"], row["entity_id"], "upsert", payload)
    existing = db.scalar(select(drill_entries.c.job_id).where(*key))
    if existing is None:
        db.execute(insert(drill_entries).values(
            job_id=job["id"], entity=row["entity"], entity_id=row["entity_id"],
            payload=payload, row_digest=digest,
        ))
    else:
        db.execute(update(drill_entries).where(*key).values(payload=payload, row_digest=digest))


def tampered(entity, payload):
    if entity == "review":
        return {**payload, "note": f"{payload['note']}（演练注入：签核内容被改动）"}
    return {**payload, "_tamper": "演练注入"}


def finish_job(db, job):
    report = verify(db, job)
    now = int(time())
    if report["ok"]:
        db.execute(delete(drill_publication))
        db.execute(insert(drill_publication).values(id=1, job_id=job["id"], published_at=now))
        db.execute(update(recovery_jobs).where(recovery_jobs.c.id == job["id"]).values(
            status=RecoveryState.PUBLISHED, report=report, finished_at=now,
        ))
        audit.record(db, "recover_publish", "worker", "recovery", job["id"])
    else:
        db.execute(update(recovery_jobs).where(recovery_jobs.c.id == job["id"]).values(
            status=RecoveryState.FAILED, failure=report["reason"][:320], report=report, finished_at=now,
        ))
        audit.record(db, "recover_fail", "worker", "recovery", job["id"])


def verify(db, job):
    target_seq = job["target_seq"]
    checked = {"segments": 0, "changes": 0, "reviews": 0}
    segments = [dict(row) for row in db.execute(
        select(backup_segments).where(backup_segments.c.first_seq <= target_seq).order_by(backup_segments.c.first_seq)
    ).mappings()]
    if job["simulate"] == "missing_segment" and segments:
        lost = segments[len(segments) // 2]
        segments = [segment for segment in segments if segment["id"] != lost["id"]]
    problem = check_coverage(db, segments, target_seq, checked)
    if problem is None:
        problem = check_journal(db, target_seq, checked)
    if problem is None:
        problem = check_evidence(db, job, checked)
    if problem is not None:
        return {"ok": False, "reason": problem, "checked": checked}
    restored = dict(db.execute(
        select(drill_entries.c.entity, func.count()).where(drill_entries.c.job_id == job["id"])
        .group_by(drill_entries.c.entity)
    ).all())
    return {
        "ok": True, "checked": checked,
        "coverage": {"first_seq": 1, "last_seq": target_seq, "segments": checked["segments"]},
        "restored": {f"{entity}s": restored.get(entity, 0) for entity in ("case", "run", "review")},
        "verified_at": int(time()),
    }


def check_coverage(db, segments, target_seq, checked):
    if not segments:
        return "没有覆盖目标时点的备份段（缺段）"
    previous = None
    for segment in segments:
        expected = "0" * 64 if previous is None else previous["digest"]
        if segment["previous"] != expected:
            return f"备份段 #{segment['id']} 的链式摘要与上一段不符（缺段或被改动）"
        rows = [dict(row) for row in db.execute(
            select(journal).where(journal.c.seq >= segment["first_seq"], journal.c.seq <= segment["last_seq"])
            .order_by(journal.c.seq)
        ).mappings()]
        if len(rows) != segment["entries"] or backups.segment_digest(rows) != segment["digest"]:
            return f"备份段 #{segment['id']} 的摘要与变更日志指纹不符"
        checked["segments"] += 1
        previous = segment
    if previous["last_seq"] < target_seq:
        return "备份覆盖未达到目标时点（缺段）"
    return None


def check_journal(db, target_seq, checked):
    rows = db.execute(select(journal).where(journal.c.seq <= target_seq).order_by(journal.c.seq)).mappings().all()
    for row in rows:
        if journal_service.fingerprint(row["entity"], row["entity_id"], row["op"], row["payload"]) != row["row_digest"]:
            return f"变更 #{row['seq']} 的原始资料指纹不符"
        checked["changes"] += 1
    return None


def check_evidence(db, job, checked):
    entries = [dict(row) for row in db.execute(
        select(drill_entries).where(drill_entries.c.job_id == job["id"])
    ).mappings()]
    by_key = {(entry["entity"], entry["entity_id"]): entry for entry in entries}
    for entry in entries:
        if entry["entity"] != "review":
            continue
        evidence = entry["payload"].get("evidence") or {}
        case = by_key.get(("case", evidence.get("case_id")))
        run = by_key.get(("run", evidence.get("run_id")))
        if case is None or run is None:
            return f"签核 #{entry['entity_id']} 对应的原始资料缺失"
        if (content_digest(case["payload"]) != evidence.get("case_digest")
                or content_digest(run["payload"]) != evidence.get("run_digest")):
            return f"签核 #{entry['entity_id']} 与原始资料或证据指纹不符"
        core = {key: entry["payload"].get(key) for key in journal_service.REVIEW_KEYS}
        if content_digest(core) != evidence.get("review_digest"):
            return f"签核 #{entry['entity_id']} 的签核内容与证据指纹不符"
        checked["reviews"] += 1
    return check_complete(db, job, by_key)


def check_complete(db, job, by_key):
    rows = db.execute(
        select(journal).where(journal.c.seq <= job["target_seq"]).order_by(journal.c.seq)
    ).mappings().all()
    latest = {}
    for row in rows:
        latest[(row["entity"], row["entity_id"])] = row
    expected = 0
    for key, row in latest.items():
        entry = by_key.get(key)
        if row["op"] == "delete":
            if entry is not None:
                return "已删除的资料仍出现在恢复副本中"
            continue
        expected += 1
        if entry is None:
            return "恢复副本缺少已落库的资料"
        if entry["row_digest"] != row["row_digest"]:
            return "恢复副本与变更日志指纹不符"
    if len(by_key) != expected:
        return "恢复副本包含目标时点之外的资料"
    return None


def published(db):
    publication = db.execute(select(drill_publication)).mappings().first()
    if publication is None:
        return None
    job = get(db, publication["job_id"])
    return {
        "job_id": job["id"], "target_at": job["target_at"], "actor": job["actor"],
        "verified_at": job["finished_at"], "published_at": publication["published_at"],
        "report": job["report"],
    }


def recovery_point(db):
    point = published(db)
    latest = db.execute(select(recovery_jobs).order_by(recovery_jobs.c.id.desc()).limit(1)).mappings().first()
    return {
        "published": point is not None,
        "recovery_point": point,
        "latest_job": dict(latest) if latest else None,
    }


def drill_evidence(db):
    point = published(db)
    if point is None:
        raise HTTPException(409, "恢复尚未核验通过，演练区暂未开放查询")
    entries = [dict(row) for row in db.execute(
        select(drill_entries).where(drill_entries.c.job_id == point["job_id"])
        .order_by(drill_entries.c.entity, drill_entries.c.entity_id)
    ).mappings()]
    grouped = {"case": [], "run": [], "review": []}
    for entry in entries:
        grouped.setdefault(entry["entity"], []).append({**entry["payload"], "row_digest": entry["row_digest"]})
    return {"recovery_point": point, "cases": grouped.get("case", []),
            "runs": grouped.get("run", []), "reviews": grouped.get("review", [])}


def drill_run_evidence(db, run_id):
    evidence = drill_evidence(db)
    run = next((item for item in evidence["runs"] if item["id"] == run_id), None)
    if run is None:
        raise HTTPException(404, "该批次不在已核验的恢复副本中")
    case = next((item for item in evidence["cases"] if item["id"] == run["case_id"]), None)
    review = next((item for item in evidence["reviews"] if item["run_id"] == run_id), None)
    return {"recovery_point": evidence["recovery_point"], "case": case, "run": run, "review": review}
