from sqlalchemy import JSON, BigInteger, Column, Integer, String, Table
from .base import metadata


# Append-only change journal. Every committed business write appends its row
# snapshot here in the same transaction, so backups never lock live tables.
journal = Table(
    "change_journal", metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("at", BigInteger, nullable=False, index=True),
    Column("entity", String(16), nullable=False),
    Column("entity_id", Integer, nullable=False),
    Column("op", String(8), nullable=False),
    Column("payload", JSON(none_as_null=True), nullable=True),
    Column("row_digest", String(64), nullable=False),
)
