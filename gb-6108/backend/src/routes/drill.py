from fastapi import APIRouter, Depends, Response

from src.config.resources import engine
from src.controllers.access import identity
from src.services import recovery
from src.utils.serial import canonical_json

# The drill area is read-only: it exposes the verified recovery point and the
# restored evidence through GET endpoints only. Restored rows are written
# exclusively by the recovery worker.
router = APIRouter(prefix="/drill", tags=["Drill Area"])


@router.get("/recovery", dependencies=[Depends(identity)])
def recovery_point():
    with engine.connect() as db:
        return recovery.recovery_point(db)


@router.get("/evidence", dependencies=[Depends(identity)])
def evidence():
    with engine.connect() as db:
        return recovery.drill_evidence(db)


@router.get("/evidence/runs/{run_id}/export", dependencies=[Depends(identity)])
def export(run_id: int):
    with engine.connect() as db:
        data = recovery.drill_run_evidence(db, run_id)
    return Response(canonical_json(data), media_type="application/json", headers={
        "Content-Disposition": f"attachment; filename=drill-evidence-{run_id}.json",
    })
