from sqlalchemy import BigInteger, Column, Integer, String, Table
from .base import metadata


# Sealed backup segments over the change journal. Segments chain through the
# previous segment digest so a missing or altered segment breaks the chain.
backup_segments = Table(
    "backup_segments", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("first_seq", Integer, unique=True, nullable=False),
    Column("last_seq", Integer, nullable=False),
    Column("entries", Integer, nullable=False),
    Column("digest", String(64), nullable=False),
    Column("previous", String(64), nullable=False),
    Column("sealed_at", BigInteger, nullable=False),
    Column("sealed_by", String(48), nullable=False),
)
