from fastapi import APIRouter, Depends

from src.config.resources import engine
from src.controllers.access import identity, operator
from src.schemas.recovery import RecoveryEntry, RecoveryInput
from src.services import recovery

router = APIRouter(prefix="/recovery", tags=["Recovery"])


@router.get("/jobs", response_model=list[RecoveryEntry], dependencies=[Depends(identity)])
def list_jobs():
    with engine.connect() as db:
        return recovery.list_jobs(db)


@router.get("/jobs/{job_id}", dependencies=[Depends(identity)])
def job_detail(job_id: int):
    with engine.connect() as db:
        return recovery.get(db, job_id)


@router.post("/jobs", response_model=RecoveryEntry, status_code=202)
def start_recovery(form: RecoveryInput, user=Depends(operator)):
    with engine.begin() as db:
        return recovery.create_job(db, form, user["username"])
