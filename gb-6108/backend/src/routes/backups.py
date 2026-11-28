from fastapi import APIRouter, Depends

from src.config.resources import engine
from src.controllers.access import identity, operator
from src.services import backups

router = APIRouter(prefix="/backups", tags=["Backups"])


@router.get("/segments", dependencies=[Depends(identity)])
def list_segments():
    with engine.connect() as db:
        return backups.list_segments(db)


@router.post("/segments", status_code=201)
def seal_segment(user=Depends(operator)):
    with engine.begin() as db:
        return backups.seal(db, user["username"])
