from enum import StrEnum


class RecoveryState(StrEnum):
    QUEUED = "queued"
    APPLYING = "applying"
    VERIFYING = "verifying"
    PUBLISHED = "published"
    FAILED = "failed"
