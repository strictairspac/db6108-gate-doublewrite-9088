from typing import Literal

from pydantic import BaseModel, Field

from src.constants.recovery_state import RecoveryState


class RecoveryInput(BaseModel):
    target_at: int = Field(strict=True, ge=1)
    simulate: Literal["missing_segment", "fingerprint_mismatch"] | None = None


class RecoveryEntry(BaseModel):
    id: int
    target_at: int
    target_seq: int
    status: RecoveryState
    progress_seq: int
    simulate: str | None
    failure: str | None
    actor: str
    created_at: int
    finished_at: int | None
