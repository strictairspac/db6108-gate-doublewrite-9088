from src.models import backups, journal, recovery  # Register the tables.
from src.models.base import metadata


def upgrade(connection):
    # Version 2 is additive: point-in-time recovery drill area tables.
    metadata.create_all(connection)
