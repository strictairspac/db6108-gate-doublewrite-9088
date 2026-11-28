from sqlalchemy import JSON, BigInteger, Column, ForeignKey, Integer, String, Table
from .base import metadata


# A point-in-time recovery run into the read-only drill area. target_seq is
# locked at creation so an interrupted recovery resumes along the same point.
recovery_jobs = Table(
    "recovery_jobs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("target_at", BigInteger, nullable=False),
    Column("target_seq", Integer, nullable=False),
    Column("status", String(16), nullable=False, index=True),
    Column("progress_seq", Integer, nullable=False, default=0),
    Column("simulate", String(24), nullable=True),
    Column("report", JSON(none_as_null=True), nullable=True),
    Column("failure", String(320), nullable=True),
    Column("actor", String(48), nullable=False),
    Column("created_at", BigInteger, nullable=False),
    Column("finished_at", BigInteger, nullable=True),
)

# Restored rows, versioned per recovery job. Only the published job's rows are
# served; a failed verification never replaces the last verified copy.
drill_entries = Table(
    "drill_entries", metadata,
    Column("job_id", ForeignKey("recovery_jobs.id"), primary_key=True),
    Column("entity", String(16), primary_key=True),
    Column("entity_id", Integer, primary_key=True),
    Column("payload", JSON, nullable=False),
    Column("row_digest", String(64), nullable=False),
)

# Singleton pointer (id=1) to the recovery job whose copy passed verification.
drill_publication = Table(
    "drill_publication", metadata,
    Column("id", Integer, primary_key=True),
    Column("job_id", ForeignKey("recovery_jobs.id"), nullable=False),
    Column("published_at", BigInteger, nullable=False),
)
